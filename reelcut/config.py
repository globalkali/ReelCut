"""Persistent configuration and API keys for the ReelCut dashboard.

Stored in `clips/settings.json` (or `.settings.json` in project root).
Keys can also be initialized from environment variables (e.g. DEEPGRAM_API_KEY).
"""

import json
import os
import re
from pathlib import Path
from typing import Any

from reelcut.paths import SETTINGS_FILE as DEFAULT_SETTINGS_FILE

DEFAULT_SETTINGS: dict[str, Any] = {
    "transcription_provider": "deepgram",  # "deepgram" | "elevenlabs" | "groq"
    "deepgram_api_key": "",
    "elevenlabs_api_key": "",
    "groq_api_key": "",
    "gemini_api_key": "",
    "deepgram_model": "nova-2",
    "elevenlabs_model": "scribe_v3",
    "groq_model": "whisper-large-v3-turbo",
}

# Setting -> environment variable used when the setting is empty.
KEY_ENV_VARS: dict[str, str] = {
    "deepgram_api_key": "DEEPGRAM_API_KEY",
    "elevenlabs_api_key": "ELEVENLABS_API_KEY",
    "groq_api_key": "GROQ_API_KEY",
    "gemini_api_key": "GEMINI_API_KEY",
}


def _settings_file(clips_root: Path | None = None) -> Path:
    if clips_root is not None:
        return Path(clips_root) / "settings.json"
    return DEFAULT_SETTINGS_FILE


def load_settings(clips_root: Path | None = None) -> dict[str, Any]:
    """Load settings from file, falling back to defaults and environment variables."""
    sfile = _settings_file(clips_root)
    stored: dict[str, Any] = {}
    if sfile.is_file():
        try:
            stored = json.loads(sfile.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            stored = {}

    merged = dict(DEFAULT_SETTINGS)
    merged.update(stored)

    # Keys left empty in the file fall back to environment variables.
    for setting, env_var in KEY_ENV_VARS.items():
        if not merged.get(setting):
            merged[setting] = os.environ.get(env_var, "").strip()

    return merged


def save_settings(updates: dict[str, Any], clips_root: Path | None = None) -> dict[str, Any]:
    """Persist settings to settings.json atomically."""
    current = load_settings(clips_root)
    for k, v in updates.items():
        if k in DEFAULT_SETTINGS and v is not None:
            current[k] = str(v).strip() if isinstance(v, str) else v

    sfile = _settings_file(clips_root)
    sfile.parent.mkdir(parents=True, exist_ok=True)
    temp = sfile.with_suffix(".tmp")
    temp.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(sfile)
    return current


def mask_key(key: str | None) -> str:
    """Mask an API key for safe display in the UI (e.g. 'dg_1234••••5678')."""
    if not key:
        return ""
    k = key.strip()
    if len(k) <= 8:
        return "••••••••"
    return f"{k[:4]}••••{k[-4:]}"


def get_public_settings(clips_root: Path | None = None) -> dict[str, Any]:
    """Return settings with masked keys and status indicators for the UI."""
    s = load_settings(clips_root)
    public: dict[str, Any] = {"transcription_provider": s.get("transcription_provider", "deepgram")}
    for setting in KEY_ENV_VARS:                       # has_<name> and <name>_masked per key
        name = setting.removesuffix("_api_key")
        key = str(s.get(setting) or "").strip()
        public[f"has_{name}"] = bool(key)
        public[f"{name}_masked"] = mask_key(key)
    for setting in ("deepgram_model", "elevenlabs_model", "groq_model"):
        public[setting] = s.get(setting, DEFAULT_SETTINGS[setting])
    return public


def verify_api_key(provider: str, api_key: str) -> tuple[bool, str]:
    """Test connection for a given provider with the specified API key.
    
    Returns (ok: bool, message: str).
    """
    import httpx

    key = (api_key or "").strip()
    if not key:
        return False, "API key cannot be blank."

    prov = provider.lower().strip()
    try:
        if prov == "deepgram":
            # Test projects endpoint: GET https://api.deepgram.com/v1/projects
            resp = httpx.get(
                "https://api.deepgram.com/v1/projects",
                headers={"Authorization": f"Token {key}"},
                timeout=8.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                projects = data.get("projects", [])
                name = projects[0].get("name", "Deepgram") if projects else "Deepgram"
                return True, f"Connected to Deepgram ({name}) successfully!"
            return False, f"Deepgram returned HTTP {resp.status_code}: {resp.text[:120]}"

        elif prov == "elevenlabs":
            resp = httpx.get(
                "https://api.elevenlabs.io/v1/models",
                headers={"xi-api-key": key},
                timeout=8.0,
            )
            if resp.status_code == 200:
                return True, "Connected to ElevenLabs successfully!"
            if resp.status_code == 403:
                # The key is real but restricted; transcription needs the Speech to Text permission.
                return True, ("ElevenLabs accepted the key. If it is a restricted key, make sure "
                              "Speech to Text is allowed for it.")
            return False, f"ElevenLabs returned HTTP {resp.status_code}: {resp.text[:120]}"

        elif prov == "groq":
            # Test models endpoint: GET https://api.groq.com/openai/v1/models
            resp = httpx.get(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {key}"},
                timeout=8.0,
            )
            if resp.status_code == 200:
                return True, "Connected to Groq Cloud API successfully!"
            return False, f"Groq returned HTTP {resp.status_code}: {resp.text[:120]}"

        elif prov == "gemini":
            # Key goes in a header, not the URL, so it never ends up in logs.
            resp = httpx.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": key},
                timeout=8.0,
            )
            if resp.status_code == 200:
                return True, "Connected to Google Gemini API successfully!"
            return False, f"Gemini returned HTTP {resp.status_code}: {resp.text[:120]}"

        else:
            return False, f"Unknown provider '{provider}'"
    except httpx.ConnectError:
        return False, "Network connection error. Check your internet connection."
    except httpx.TimeoutException:
        return False, "Request timed out connecting to the API."
    except Exception as exc:
        return False, f"Connection test failed: {exc}"



TRANSCRIPTION_PROVIDERS = ("deepgram", "elevenlabs", "groq")
PROVIDER_LABELS = {"deepgram": "Deepgram", "elevenlabs": "ElevenLabs", "groq": "Groq", "gemini": "Google Gemini"}
_NETWORK_FAILURES = ("Network connection error", "Request timed out", "Connection test failed")


def guess_providers(api_key: str) -> list[str]:
    """Transcription providers to try for `api_key`, most likely first, from its format.

    Groq keys start with gsk_, current ElevenLabs keys with sk_; Deepgram keys
    are 40 hex characters and older ElevenLabs keys 32. Anything else is tried
    against every provider.
    """
    key = (api_key or "").strip()
    if key.startswith("gsk_"):
        first = ["groq"]
    elif key.startswith("sk_"):
        first = ["elevenlabs"]
    elif re.fullmatch(r"[0-9a-fA-F]{40}", key):
        first = ["deepgram"]
    elif re.fullmatch(r"[0-9a-fA-F]{32}", key):
        first = ["elevenlabs"]
    else:
        first = []
    return first + [p for p in TRANSCRIPTION_PROVIDERS if p not in first]


def detect_key_provider(api_key: str, check=None) -> dict[str, Any]:
    """Work out which company a transcription key belongs to by testing it live.

    Returns {"provider": name or None, "ok": bool, "message": str}. `check` is
    `verify_api_key` (replaceable in tests).
    """
    check = check or verify_api_key
    key = (api_key or "").strip()
    if not key:
        return {"provider": None, "ok": False, "message": "Paste an API key first."}
    if key.startswith("AIza"):
        return {"provider": None, "ok": False,
                "message": "That looks like a Google Gemini key. Put it in the Gemini box below."}

    guesses = guess_providers(key)
    for name in guesses:
        ok, message = check(name, key)
        if ok:
            return {"provider": name, "ok": True,
                    "message": f"{PROVIDER_LABELS[name]} key. {message}"}
        if message.startswith(_NETWORK_FAILURES):
            return {"provider": None, "ok": False, "message": message}
    return {"provider": None, "ok": False,
            "message": "Deepgram, ElevenLabs and Groq all rejected this key. Check that it was copied in full."}


test_api_key = verify_api_key
