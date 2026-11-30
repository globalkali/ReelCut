import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from clipper.config import (
    DEFAULT_SETTINGS,
    get_public_settings,
    load_settings,
    mask_key,
    save_settings,
    verify_api_key,
)
from clipper.models import Word
from clipper.server import create_app
from clipper.transcribe import Transcriber, transcribe_deepgram, transcribe_groq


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
