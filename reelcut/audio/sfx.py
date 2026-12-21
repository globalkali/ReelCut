"""Sound-effect library: finds a sound for each kind of moment.

Sounds are grouped by category. Each category is looked up first in your own
pack (`library/sfx/<category>/`), then in the built-in fallbacks
(`reelcut/assets/sfx/`). Adding a file to a category folder is enough for it
to be used; no code change is needed.
"""

import zlib
from pathlib import Path

from reelcut.paths import BUNDLED_SFX_DIR, SFX_LIBRARY_DIR

AUDIO_EXTENSIONS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".opus"}

# category -> what it is for (shown in docs and the API)
CATEGORIES: dict[str, str] = {
    "whoosh": "Zoom-ins and transitions",
    "pop": "Light accents on emphasis moments",
    "impact": "Punches, hits and bass drops",
    "reveal": "Reveals and wins",
    "reaction": "Meme reactions",
    "tension": "Suspense and build-ups",
    "ui": "Everyday sounds: shutter, register, typewriter, bleep",
}

# Built-in fallback per category (only these two ship with the code).
BUNDLED: dict[str, str] = {"whoosh": "whoosh.wav", "pop": "pop.wav"}


def sounds(category: str, library_dir: Path | None = None) -> list[Path]:
    """Every sound in your pack for `category`, sorted by name."""
    folder = Path(library_dir or SFX_LIBRARY_DIR) / category
    if not folder.is_dir():
        return []
    return sorted(
        (p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS),
        key=lambda p: p.name.lower(),
    )


def pick(
    category: str,
    seed: int | str = 0,
    library_dir: Path | None = None,
    bundled_dir: Path | None = None,
) -> Path | None:
    """One sound for `category`: a stable choice from your pack, else the built-in one.

    The same `seed` (for example the clip id) always gives the same sound, so a
    clip keeps a consistent sound while different clips get some variety.
    """
    options = sounds(category, library_dir)
    if options:
        return options[zlib.crc32(f"{category}:{seed}".encode()) % len(options)]
    name = BUNDLED.get(category)
    if name:
        path = Path(bundled_dir or BUNDLED_SFX_DIR) / name
        if path.is_file():
            return path
    return None


def library_summary(library_dir: Path | None = None) -> dict[str, list[str]]:
    """Category -> file names in your pack (empty list when a category has none)."""
    return {cat: [p.name for p in sounds(cat, library_dir)] for cat in CATEGORIES}
