import pytest
from fastapi.testclient import TestClient

from reelcut.config import detect_key_provider, guess_providers


def fake_check(valid_for: str | None, calls: list | None = None, network_down: bool = False):
    def check(provider, key):
        if calls is not None:
            calls.append(provider)
        if network_down:
            return False, "Network connection error. Check your internet connection."
        if provider == valid_for:
            return True, "Connected."
        return False, f"{provider} returned HTTP 401: invalid"
    return check


@pytest.mark.parametrize("key, first", [
    ("gsk_abc123", "groq"),
    ("sk_0123456789abcdef0123456789abcdef0123456789abcdef", "elevenlabs"),
    ("0123456789abcdef0123456789abcdef01234567", "deepgram"),     # 40 hex
    ("0123456789abcdef0123456789abcdef", "elevenlabs"),           # 32 hex, older ElevenLabs keys
])
def test_guess_orders_by_key_format(key, first):
    order = guess_providers(key)
    assert order[0] == first and sorted(order) == ["deepgram", "elevenlabs", "groq"]


def test_detects_the_provider_that_accepts_the_key():
    calls = []
    result = detect_key_provider("sk_" + "a" * 48, check=fake_check("elevenlabs", calls))
    assert result["provider"] == "elevenlabs" and result["ok"] and "ElevenLabs key" in result["message"]
    assert calls == ["elevenlabs"]                      # the format guess was right: one request


def test_unusual_format_still_found_by_trying_the_others():
    calls = []
    result = detect_key_provider("weird-key-format", check=fake_check("groq", calls))
    assert result["provider"] == "groq" and calls == ["deepgram", "elevenlabs", "groq"]


def test_rejected_everywhere_and_network_errors_and_gemini_keys():
    assert detect_key_provider("nope", check=fake_check(None))["provider"] is None
    calls = []
    down = detect_key_provider("gsk_x", check=fake_check(None, calls, network_down=True))
    assert down["ok"] is False and "Network" in down["message"] and calls == ["groq"]   # stops at once
    assert "Gemini" in detect_key_provider("AIzaSyABC", check=fake_check(None))["message"]
    assert detect_key_provider("   ")["ok"] is False


def test_detect_key_endpoint(tmp_path, monkeypatch):
    from reelcut.server import app as server

    monkeypatch.setattr(server, "detect_key_provider",
                        lambda key: {"provider": "deepgram", "ok": True, "message": "Deepgram key."})
    with TestClient(server.create_app(clips_root=tmp_path)) as client:
        res = client.post("/api/settings/detect-key", json={"api_key": "x" * 40})
    assert res.status_code == 200 and res.json()["provider"] == "deepgram"
