import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from reelcut.config import (
    get_public_settings,
    load_settings,
    mask_key,
    save_settings,
)
from reelcut.server.app import create_app
from reelcut.speech.transcribe import Transcriber, transcribe_deepgram, transcribe_groq


def test_mask_key():
    assert mask_key("") == ""
    assert mask_key("12345") == "••••••••"
    assert mask_key("dg_sec_1234567890abcdef") == "dg_s••••cdef"


def test_settings_load_save(tmp_path: Path):
    settings = load_settings(tmp_path)
    assert settings["transcription_provider"] == "deepgram"
    assert settings["deepgram_api_key"] == ""

    saved = save_settings({"deepgram_api_key": "dg_test123456789"}, tmp_path)
    assert saved["deepgram_api_key"] == "dg_test123456789"

    reloaded = load_settings(tmp_path)
    assert reloaded["deepgram_api_key"] == "dg_test123456789"

    public = get_public_settings(tmp_path)
    assert public["has_deepgram"] is True
    assert "dg_t" in public["deepgram_masked"]
    assert public["has_groq"] is False


def test_server_settings_endpoints(tmp_path: Path):
    app = create_app(clips_root=tmp_path)
    client = TestClient(app)

    # GET /api/settings
    resp = client.get("/api/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert "transcription_provider" in data
    assert data["has_deepgram"] is False

    # POST /api/settings
    resp = client.post(
        "/api/settings",
        json={
            "transcription_provider": "deepgram",
            "deepgram_api_key": "dg_my_secret_token_123",
            "groq_api_key": "gsk_groq_key_999",
        },
    )
    assert resp.status_code == 200
    updated = resp.json()
    assert updated["has_deepgram"] is True
    assert updated["has_groq"] is True
    assert updated["transcription_provider"] == "deepgram"


def test_transcriber_raises_when_no_keys_configured(tmp_path: Path):
    # Ensure empty settings
    save_settings({"deepgram_api_key": "", "groq_api_key": ""}, tmp_path)
    transcriber = Transcriber(clips_root=tmp_path)

    with pytest.raises(RuntimeError, match="No speech transcription API key configured"):
        transcriber.words(tmp_path / "dummy.mp4")


def test_transcribe_deepgram_parsing():
    mock_payload = {
        "results": {
            "channels": [
                {
                    "detected_language": "en",
                    "alternatives": [
                        {
                            "transcript": "Hello world this is a test",
                            "words": [
                                {"word": "hello", "punctuated_word": "Hello,", "start": 0.1, "end": 0.5},
                                {"word": "world", "punctuated_word": "world!", "start": 0.6, "end": 1.0},
                                {"word": "this", "punctuated_word": "this", "start": 1.2, "end": 1.4},
                                {"word": "is", "punctuated_word": "is", "start": 1.5, "end": 1.6},
                                {"word": "a", "punctuated_word": "a", "start": 1.7, "end": 1.8},
                                {"word": "test", "punctuated_word": "test.", "start": 1.9, "end": 2.3},
                            ],
                        }
                    ],
                }
            ]
        }
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload

    with patch("httpx.Client.post", return_value=mock_resp):
        lang, words = transcribe_deepgram(b"fake audio", api_key="test_key")

    assert lang == "en"
    assert len(words) == 6
    assert words[0].text == "Hello,"
    assert words[0].start == 0.1
    assert words[0].end == 0.5
    assert words[-1].text == "test."


def test_transcribe_groq_parsing():
    mock_payload = {
        "text": "Hello world testing Groq",
        "language": "en",
        "words": [
            {"word": "Hello", "start": 0.0, "end": 0.4},
            {"word": "world", "start": 0.5, "end": 0.9},
            {"word": "testing", "start": 1.0, "end": 1.4},
            {"word": "Groq", "start": 1.5, "end": 1.9},
        ],
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = mock_payload

    with patch("httpx.Client.post", return_value=mock_resp):
        lang, words = transcribe_groq(b"fake audio", api_key="test_key")

    assert lang == "en"
    assert len(words) == 4
    assert words[0].text == "Hello"
    assert words[0].start == 0.0


def _resp(status, payload=None, text=""):
    r = MagicMock()
    r.status_code = status
    r.json.return_value = payload or {}
    r.text = text or json.dumps(payload or {})
    return r


ELEVEN_RESPONSE = {
    "language_code": "eng",
    "language_probability": 0.98,
    "text": "Hello there (laughter)",
    "words": [
        {"text": "Hello", "type": "word", "start": 0.12, "end": 0.5, "speaker_id": "speaker_0", "logprob": -0.1},
        {"text": " ", "type": "spacing", "start": 0.5, "end": 0.55, "speaker_id": "speaker_0", "logprob": 0},
        {"text": "there.", "type": "word", "start": 0.55, "end": 0.9, "speaker_id": "speaker_1", "logprob": -0.2},
        {"text": "(laughter)", "type": "audio_event", "start": 1.0, "end": 2.0, "speaker_id": None, "logprob": 0},
    ],
}


def test_transcribe_elevenlabs_parsing_skips_spacing_and_audio_events():
    from reelcut.speech.transcribe import transcribe_elevenlabs

    with patch("httpx.Client.post", return_value=_resp(200, ELEVEN_RESPONSE)) as post:
        lang, words = transcribe_elevenlabs(b"mp3", api_key="sk_test", language="en")
    assert lang == "en"                                   # ISO 639-3 "eng" -> "en"
    assert [(w.text, w.start, w.end, w.speaker) for w in words] == [
        ("Hello", 0.12, 0.5, 0), ("there.", 0.55, 0.9, 1)]
    kwargs = post.call_args.kwargs
    assert kwargs["headers"] == {"xi-api-key": "sk_test"}
    assert kwargs["data"]["model_id"] == "scribe_v3"
    assert kwargs["data"]["language_code"] == "en"
    assert kwargs["data"]["tag_audio_events"] == "false" and kwargs["data"]["diarize"] == "true"
    assert post.call_args.args[0] == "https://api.elevenlabs.io/v1/speech-to-text"


def test_transcribe_elevenlabs_falls_back_when_model_is_rejected():
    from reelcut.speech.transcribe import transcribe_elevenlabs

    rejected = _resp(422, text='{"detail": [{"loc": ["body", "model_id"], "msg": "invalid model"}]}')
    with patch("httpx.Client.post", side_effect=[rejected, _resp(200, ELEVEN_RESPONSE)]) as post:
        _, words = transcribe_elevenlabs(b"mp3", api_key="sk_test")
    assert len(words) == 2
    assert [c.kwargs["data"]["model_id"] for c in post.call_args_list] == ["scribe_v3", "scribe_v2"]


def test_transcribe_elevenlabs_reports_errors():
    from reelcut.speech.transcribe import transcribe_elevenlabs

    with patch("httpx.Client.post", return_value=_resp(401, text='{"detail": "invalid_api_key"}')):
        with pytest.raises(RuntimeError, match="ElevenLabs transcription failed \\(HTTP 401\\)"):
            transcribe_elevenlabs(b"mp3", api_key="sk_bad")
    with pytest.raises(ValueError):
        transcribe_elevenlabs(b"mp3", api_key="  ")


def test_select_provider_prefers_choice_then_first_with_a_key():
    from reelcut.speech.transcribe import select_provider

    assert select_provider({"transcription_provider": "elevenlabs", "elevenlabs_api_key": "k"}) == "elevenlabs"
    assert select_provider({"transcription_provider": "elevenlabs", "groq_api_key": "k"}) == "groq"
    assert select_provider({"transcription_provider": "groq", "deepgram_api_key": "a",
                            "elevenlabs_api_key": "b"}) == "deepgram"
    assert select_provider({"transcription_provider": "deepgram"}) is None


def test_elevenlabs_key_from_env_and_in_public_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "sk_from_environment")
    s = load_settings(tmp_path)
    assert s["elevenlabs_api_key"] == "sk_from_environment" and s["elevenlabs_model"] == "scribe_v3"
    public = get_public_settings(tmp_path)
    assert public["has_elevenlabs"] is True and public["elevenlabs_masked"] == "sk_f••••ment"
    assert "elevenlabs_api_key" not in public


def test_verify_elevenlabs_key():
    from reelcut.config import verify_api_key

    with patch("httpx.get", return_value=_resp(200, {})) as get:
        ok, msg = verify_api_key("elevenlabs", "sk_test")
    assert ok and "ElevenLabs" in msg
    assert get.call_args.kwargs["headers"] == {"xi-api-key": "sk_test"}
    with patch("httpx.get", return_value=_resp(401, text="invalid")):
        assert verify_api_key("elevenlabs", "sk_bad")[0] is False
