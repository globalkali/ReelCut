"""Speech to timed words using Cloud APIs (Deepgram / Groq).

Zero local AI dependencies (no WhisperX, no PyTorch, no HuggingFace).
Transcribes audio in seconds with minimal RAM and CPU usage.
API keys are configured in the Dashboard Settings or via environment variables:
  - DEEPGRAM_API_KEY
  - GROQ_API_KEY
"""

import subprocess
import warnings
from pathlib import Path
from typing import Any

import httpx

from .config import load_settings
from .models import Word
from .timing import clean_words


def extract_audio_mp3(media: Path) -> bytes:
    """Extract 16kHz mono 48kbps MP3 audio bytes using FFmpeg."""
    media_path = Path(media).resolve()
    if not media_path.is_file():
        raise FileNotFoundError(f"Media file not found: {media_path}")

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "48k",
        "-f",
        "mp3",
        "pipe:1",
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")
        raise RuntimeError(f"FFmpeg failed to extract audio from {media_path.name}: {err[:200]}")
    if not proc.stdout:
        raise RuntimeError(f"FFmpeg extracted 0 bytes of audio from {media_path.name}.")
    return proc.stdout


def transcribe_deepgram(
    audio_bytes: bytes,
    api_key: str,
    model: str = "nova-2",
    language: str | None = None,
    timeout: float = 120.0,
) -> tuple[str | None, list[Word]]:
    """Transcribe audio bytes using Deepgram's Listen API.
    
    Returns (detected_language, list[Word]).
    """
    key = api_key.strip()
    if not key:
        raise ValueError("Deepgram API key is required.")

    params = {
        "model": model or "nova-2",
        "smart_format": "true",
        "punctuate": "true",
        "utterances": "true",
        "diarize": "true",
    }
    if language:
        l = language.strip().lower()
        if l in ("hinglish", "hi-latn"):
            params["language"] = "hi-Latn"
        else:
            params["language"] = language
    else:
        params["detect_language"] = "true"

    headers = {
        "Authorization": f"Token {key}",
        "Content-Type": "audio/mp3",
    }

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            "https://api.deepgram.com/v1/listen",
            params=params,
            headers=headers,
            content=audio_bytes,
        )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Deepgram transcription failed (HTTP {resp.status_code}): {resp.text[:200]}"
        )

    data = resp.json()
    results = data.get("results", {})
    channels = results.get("channels", [])
    if not channels:
        return None, []

    channel = channels[0]
    detected_lang = channel.get("detected_language") or language
    alts = channel.get("alternatives", [])
    if not alts:
        return detected_lang, []

    alt = alts[0]
    raw_words = alt.get("words", [])

    words: list[Word] = []
    for item in raw_words:
        text = (item.get("punctuated_word") or item.get("word") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", start + 0.1))
        except (ValueError, TypeError):
            continue
        if end <= start:
            end = start + 0.05
        spk_val = item.get("speaker")
        speaker = int(spk_val) if spk_val is not None else None
        words.append(Word(text=text, start=round(start, 3), end=round(end, 3), speaker=speaker))

    return detected_lang, clean_words(words)


def transcribe_groq(
    audio_bytes: bytes,
    api_key: str,
    model: str = "whisper-large-v3-turbo",
    language: str | None = None,
    timeout: float = 120.0,
) -> tuple[str | None, list[Word]]:
    """Transcribe audio bytes using Groq's OpenAI-compatible Audio API.
    
    Returns (detected_language, list[Word]).
    """
    key = api_key.strip()
    if not key:
        raise ValueError("Groq API key is required.")

    # Max upload size on Groq is 25MB. At 48kbps MP3, 25MB is ~70 minutes of audio.
    if len(audio_bytes) > 25 * 1024 * 1024:
        raise ValueError(
            "Audio exceeds Groq's 25MB limit. Please use Deepgram for long videos."
        )

    headers = {"Authorization": f"Bearer {key}"}
    data: dict[str, Any] = {
        "model": model or "whisper-large-v3-turbo",
        "response_format": "verbose_json",
        "timestamp_granularities[]": "word",
    }
    if language:
        l = language.strip().lower()
        if l in ("hinglish", "hi-latn"):
            data["language"] = "hi"
        else:
            # Whisper expects ISO 639-1 two-letter code
            data["language"] = l.split("-")[0]

    files = {"file": ("audio.mp3", audio_bytes, "audio/mpeg")}

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers=headers,
            data=data,
            files=files,
        )

    if resp.status_code != 200:
        raise RuntimeError(
            f"Groq transcription failed (HTTP {resp.status_code}): {resp.text[:200]}"
        )

    result = resp.json()
    detected_lang = result.get("language") or language
    raw_words = result.get("words", [])

    words: list[Word] = []
    for item in raw_words:
        text = str(item.get("word") or "").strip()
        if not text:
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", start + 0.1))
        except (ValueError, TypeError):
            continue
        if end <= start:
            end = start + 0.05
        words.append(Word(text=text, start=round(start, 3), end=round(end, 3)))

    return detected_lang, clean_words(words)


class Transcriber:
    """Cloud API speech-to-words transcriber (Deepgram / Groq).
    
    Replaces local WhisperX entirely. Zero PyTorch, zero local model downloads,
    minimal RAM and lightning-fast execution.
    """

    def __init__(
        self,
        model: str = "base",
        language: str | None = None,
        clips_root: Path | None = None,
    ):
        self.language = language
        self.clips_root = clips_root
        self._custom_model = model

    def words(self, media: Path) -> list[Word]:
        """Extract audio and transcribe to timestamped Word objects via Cloud API."""
        settings = load_settings(self.clips_root)
        provider = (settings.get("transcription_provider") or "deepgram").lower().strip()
        dg_key = (settings.get("deepgram_api_key") or "").strip()
        groq_key = (settings.get("groq_api_key") or "").strip()

        # Determine which provider to use based on settings and available keys.
        selected_provider: str | None = None
        if provider == "deepgram" and dg_key:
            selected_provider = "deepgram"
        elif provider == "groq" and groq_key:
            selected_provider = "groq"
        elif dg_key:
            selected_provider = "deepgram"
        elif groq_key:
            selected_provider = "groq"

        if not selected_provider:
            raise RuntimeError(
                "No speech transcription API key configured. "
                "Please open Settings in the Clipper Dashboard (gear icon in the top right) "
                "and enter your Deepgram or Groq API key."
            )

        # Extract lightweight 48kbps mono MP3 bytes
        audio_bytes = extract_audio_mp3(media)

        if selected_provider == "deepgram":
            dg_model = settings.get("deepgram_model") or "nova-2"
            detected_lang, words = transcribe_deepgram(
                audio_bytes,
                api_key=dg_key,
                model=dg_model,
                language=self.language,
            )
        else:
            groq_model = settings.get("groq_model") or "whisper-large-v3-turbo"
            detected_lang, words = transcribe_groq(
                audio_bytes,
                api_key=groq_key,
                model=groq_model,
                language=self.language,
            )

        if detected_lang and not self.language:
            self.language = detected_lang

        return words
