"""Every file and folder ReelCut reads or writes, defined in one place.

Change a location here and the whole app follows. Folders that hold your own
data (clips, music, sound effects) can also be moved with environment variables.
"""

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
REPO_ROOT = PACKAGE_DIR.parent


def _env_dir(name: str, default: Path) -> Path:
    value = (os.environ.get(name) or "").strip()
    return Path(value).expanduser() if value else default


# Files shipped with the code
ASSETS_DIR = PACKAGE_DIR / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"                      # caption fonts, used by FFmpeg, Remotion and the dashboard
BUNDLED_SFX_DIR = ASSETS_DIR / "sfx"                  # small built-in sound effects (always available)
MODELS_DIR = ASSETS_DIR / "models"
YUNET_MODEL = MODELS_DIR / "face_detection_yunet_2023mar.onnx"
REMOTION_DIR = PACKAGE_DIR / "captions" / "remotion"  # Node project for animated captions
WEB_DIST = REPO_ROOT / "web" / "dist"                 # built dashboard (npm run build)

# Your own data (ignored by git)
CLIPS_DIR = _env_dir("REELCUT_CLIPS_DIR", REPO_ROOT / "clips")      # projects, renders, settings.json
SETTINGS_FILE = CLIPS_DIR / "settings.json"                          # API keys typed into the dashboard
LIBRARY_DIR = REPO_ROOT / "library"
MUSIC_DIR = _env_dir("REELCUT_MUSIC_DIR", LIBRARY_DIR / "music")    # background music tracks
SFX_LIBRARY_DIR = _env_dir("REELCUT_SFX_DIR", LIBRARY_DIR / "sfx")  # your sound-effect pack, by category
