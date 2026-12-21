"""Speech to timed words using cloud APIs (Deepgram, ElevenLabs or Groq).

No local AI models: only a small MP3 of the audio track is uploaded.
API keys are set in the dashboard settings or with environment variables:
DEEPGRAM_API_KEY, ELEVENLABS_API_KEY, GROQ_API_KEY.

To add a provider, write a `transcribe_<name>()` function returning
`(language, words)` and register it in `PROVIDERS` at the bottom.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import httpx

from reelcut.config import load_settings
from reelcut.models import Word
from reelcut.speech.timing import clean_words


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


# ElevenLabs reports ISO 639-3 codes for some languages; the rest of ReelCut uses ISO 639-1.
_ISO3_TO_ISO1 = {
    "eng": "en", "hin": "hi", "urd": "ur", "spa": "es", "fra": "fr", "deu": "de", "ita": "it",
    "por": "pt", "rus": "ru", "jpn": "ja", "kor": "ko", "zho": "zh", "cmn": "zh", "ara": "ar",
    "tur": "tr", "nld": "nl", "pol": "pl", "ind": "id", "vie": "vi", "tha": "th", "ben": "bn",
    "pan": "pa", "tam": "ta", "tel": "te", "mar": "mr", "guj": "gu", "fas": "fa", "ukr": "uk",
    "swe": "sv", "msa": "ms", "fil": "tl", "tgl": "tl",
}

ELEVENLABS_FALLBACK_MODEL = "scribe_v2"


def _elevenlabs_request(client, audio_bytes: bytes, key: str, model: str, language: str | None):
    data: dict[str, Any] = {
        "model_id": model,
        "timestamps_granularity": "word",
        "diarize": "true",            # speaker ids drive the face framing
        "tag_audio_events": "false",  # keep "(laughter)" etc. out of the captions
    }
    if language:
        lang = language.strip().lower()
        data["language_code"] = "hi" if lang in ("hinglish", "hi-latn") else lang.split("-")[0]
    return client.post(
        "https://api.elevenlabs.io/v1/speech-to-text",
        headers={"xi-api-key": key},
        data=data,
        files={"file": ("audio.mp3", audio_bytes, "audio/mpeg")},
    )


def transcribe_elevenlabs(
    audio_bytes: bytes,
    api_key: str,
    model: str = "scribe_v3",
    language: str | None = None,
    timeout: float = 600.0,
) -> tuple[str | None, list[Word]]:
    """Transcribe audio bytes with ElevenLabs Scribe (speech-to-text).

    Returns (detected_language, list[Word]). If the account rejects the chosen
    model, it retries once with `scribe_v2`.
    """
    key = api_key.strip()
    if not key:
        raise ValueError("ElevenLabs API key is required.")
    model = model or "scribe_v3"

    with httpx.Client(timeout=timeout) as client:
        resp = _elevenlabs_request(client, audio_bytes, key, model, language)
        if (resp.status_code in (400, 422) and "model" in resp.text.lower()
                and model != ELEVENLABS_FALLBACK_MODEL):
            resp = _elevenlabs_request(client, audio_bytes, key, ELEVENLABS_FALLBACK_MODEL, language)

    if resp.status_code != 200:
        raise RuntimeError(
            f"ElevenLabs transcription failed (HTTP {resp.status_code}): {resp.text[:200]}"
        )

    result = resp.json()
    code = (result.get("language_code") or "").strip().lower()
    detected_lang = _ISO3_TO_ISO1.get(code, code) or language

    words: list[Word] = []
    for item in result.get("words") or []:
        if item.get("type", "word") != "word":   # skip "spacing" and "audio_event" entries
            continue
        text = str(item.get("text") or "").strip()
        if not text or item.get("start") is None:
            continue
        try:
            start = float(item["start"])
            end = float(item.get("end") if item.get("end") is not None else start + 0.1)
        except (ValueError, TypeError):
            continue
        if end <= start:
            end = start + 0.05
        speaker = None
        spk = str(item.get("speaker_id") or "")
        digits = spk.rsplit("_", 1)[-1]
        if digits.isdigit():
            speaker = int(digits)
        words.append(Word(text=text, start=round(start, 3), end=round(end, 3), speaker=speaker))

    return detected_lang, clean_words(words)


class Transcriber:
    """Speech to timed words with whichever provider is chosen in the settings.

    Uses the chosen provider when it has a key, otherwise the first provider in
    `PROVIDERS` that has one.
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
        name = select_provider(settings)
        if name is None:
            raise RuntimeError(
                "No speech transcription API key configured. "
                "Please open Settings in the ReelCut dashboard (gear icon in the top right) "
                "and enter your Deepgram, ElevenLabs or Groq API key."
            )
        provider = PROVIDERS[name]
        audio_bytes = extract_audio_mp3(media)   # small 48 kbps mono MP3, the only thing uploaded
        detected_lang, words = provider.transcribe(
            audio_bytes,
            api_key=settings[provider.key_setting].strip(),
            model=settings.get(provider.model_setting) or provider.default_model,
            language=self.language,
        )

        if detected_lang and not self.language:
            self.language = detected_lang

        return words


@dataclass(frozen=True)
class Provider:
    label: str
    transcribe: Callable[..., tuple[str | None, list[Word]]]
    key_setting: str
    model_setting: str
    default_model: str


# Order matters: when the chosen provider has no key, the first one with a key is used.
PROVIDERS: dict[str, Provider] = {
    "deepgram": Provider("Deepgram", transcribe_deepgram, "deepgram_api_key", "deepgram_model", "nova-2"),
    "elevenlabs": Provider("ElevenLabs", transcribe_elevenlabs, "elevenlabs_api_key", "elevenlabs_model", "scribe_v3"),
    "groq": Provider("Groq", transcribe_groq, "groq_api_key", "groq_model", "whisper-large-v3-turbo"),
}


def select_provider(settings: dict) -> str | None:
    """The provider to use: the chosen one if it has a key, else the first with a key."""
    def has_key(name: str) -> bool:
        return bool(str(settings.get(PROVIDERS[name].key_setting) or "").strip())

    chosen = str(settings.get("transcription_provider") or "deepgram").lower().strip()
    if chosen in PROVIDERS and has_key(chosen):
        return chosen
    return next((name for name in PROVIDERS if has_key(name)), None)
