"""Persistent configuration and API keys for the Clipper Dashboard.

Stored in `clips/settings.json` (or `.settings.json` in project root).
Keys can also be initialized from environment variables (e.g. DEEPGRAM_API_KEY).
"""

import json
import os
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SETTINGS_FILE = REPO_ROOT / "clips" / "settings.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "transcription_provider": "deepgram",  # "deepgram" | "groq"
    "deepgram_api_key": "",
    "groq_api_key": "",
    "gemini_api_key": "",
    "deepgram_model": "nova-2",
    "groq_model": "whisper-large-v3-turbo",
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

    # If keys are empty in stored file, check environment variables as fallbacks.
    if not merged.get("deepgram_api_key"):
        merged["deepgram_api_key"] = os.environ.get("DEEPGRAM_API_KEY", "").strip()
    if not merged.get("groq_api_key"):
        merged["groq_api_key"] = os.environ.get("GROQ_API_KEY", "").strip()
    if not merged.get("gemini_api_key"):
        merged["gemini_api_key"] = os.environ.get("GEMINI_API_KEY", "").strip()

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
    dg_key = s.get("deepgram_api_key", "").strip()
    groq_key = s.get("groq_api_key", "").strip()
    gemini_key = s.get("gemini_api_key", "").strip()

    return {
        "transcription_provider": s.get("transcription_provider", "deepgram"),
        "has_deepgram": bool(dg_key),
        "deepgram_masked": mask_key(dg_key),
        "has_groq": bool(groq_key),
        "groq_masked": mask_key(groq_key),
        "has_gemini": bool(gemini_key),
        "gemini_masked": mask_key(gemini_key),
        "deepgram_model": s.get("deepgram_model", "nova-2"),
        "groq_model": s.get("groq_model", "whisper-large-v3-turbo"),
    }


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


test_api_key = verify_api_key
