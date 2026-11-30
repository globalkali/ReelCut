"""Optional caption renderer: animated captions drawn by the Remotion project."""

import json
import shutil
from pathlib import Path

from .captions import caption_grouping, timed_chunks
from .ffmpeg_cmds import ORIENTATION_DIMS, level_audio_filter, run, temp_env_near
from .models import Word

PROJECT = Path(__file__).resolve().parent.parent / "remotion"
CLI_ENTRY = Path("node_modules") / "@remotion" / "cli" / "remotion-cli.js"
FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"


def is_installed(project: Path = PROJECT) -> bool:
    return (project / CLI_ENTRY).exists()


def font_files_for(style: dict | None, fonts_dir: Path = FONTS_DIR) -> list[dict]:
    """Bundled font files for the families a style uses: [{family, weight, file}].

    Files are named `<FamilyWithoutSpaces>-<weight>.ttf` (see assets/download_fonts.py).
    """
    s = style or {}
    families = {str(s.get("font") or "").strip()}
    for line in s.get("lines") or []:
        if isinstance(line, dict) and line.get("font"):
            families.add(str(line["font"]).strip())
    out: list[dict] = []
    if not fonts_dir.is_dir():
        return out
    for family in sorted(f for f in families if f):
        stem = family.replace(" ", "")
        for path in sorted(fonts_dir.glob(f"{stem}-*.ttf")):
            weight = path.stem.rsplit("-", 1)[-1]
            if weight.isdigit():
                out.append({"family": family, "weight": weight, "file": f"fonts/{path.name}"})
    return out


def build_props(
    video_name: str,
    words: list[Word],
    highlight: str,
    fps: float,
    duration: float,
    style: dict | None = None,
    orientation: str = "9:16",
    width: int | None = None,
    height: int | None = None,
) -> dict:
    if width is None or height is None:
        w, h = ORIENTATION_DIMS.get(orientation, (1080, 1920))
    else:
        w, h = width, height

    s = dict(style or {})
    max_words, max_chars = caption_grouping(s)

    return {
        "videoFile": video_name,
        "chunks": timed_chunks(
            words,
            max_words=max_words,
            uppercase=s.get("uppercase", True) is not False,
            max_chars=max_chars,
        ),
        "highlight": highlight.strip().lstrip("#").upper(),
        "fps": fps,
        "durationInSeconds": duration,
        "style": s,
        "fontFiles": font_files_for(s),
        "orientation": orientation,
        "width": w,
        "height": h,
    }


def render(
    clip: Path,
    words: list[Word],
    dst: Path,
    highlight: str,
    fps: float,
    duration: float,
    project: Path = PROJECT,
    style: dict | None = None,
    orientation: str = "9:16",
    normalize_audio: bool = False,
) -> None:
    """Render `clip` with animated captions to `dst`.

    With `normalize_audio`, the audio gets the same -14 LUFS loudness pass as the
    FFmpeg renderer, so clips sound the same whichever renderer made them.
    """
    if not is_installed(project):
        raise RuntimeError(
            f"the Remotion renderer is not installed. Run `npm install` in {project} "
            f"once, or use the default renderer (leave out --renderer remotion)."
        )

    # Remotion copies the whole public folder into its bundle, so give it a
    # folder holding only this clip.
    public = clip.parent / f"{clip.stem}_public"
    public.mkdir(exist_ok=True)
    shutil.copyfile(clip, public / clip.name)
    props = build_props(
        clip.name,
        words,
        highlight,
        fps,
        duration,
        style=style,
        orientation=orientation,
    )
    # Only the font files this style uses go into the bundle.
    if props["fontFiles"]:
        (public / "fonts").mkdir(exist_ok=True)
        for f in props["fontFiles"]:
            shutil.copyfile(FONTS_DIR / Path(f["file"]).name, public / f["file"])
    props_file = public / "props.json"
    props_file.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    # The intermediate file must NOT be inside the public dir: Remotion serves that
    # folder during the render and the final stitch fails ("Conversion failed!").
    env = temp_env_near(dst)  # Remotion's frame cache must not land on a full C: drive
    rendered = dst.with_name(f"{dst.stem}_remotion_tmp.mp4") if normalize_audio else dst
    try:
        run(
            [
                "node", str(CLI_ENTRY), "render", "src/index.js", "Captioned", str(rendered),
                f"--props={props_file}",
                f"--public-dir={public}",
                "--codec=h264", "--crf=20",
                "--log=error",
            ],
            cwd=project,
            env=env,
        )
        if normalize_audio:
            run([
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(rendered),
                "-c:v", "copy",
                "-af", level_audio_filter(rendered), "-ar", "44100", "-ac", "2",
                "-c:a", "aac", "-b:a", "160k",
                "-movflags", "+faststart",
                str(dst),
            ], env=env)
    finally:
        shutil.rmtree(public, ignore_errors=True)
        if rendered != dst:
            rendered.unlink(missing_ok=True)
        shutil.rmtree(env["TEMP"], ignore_errors=True)
