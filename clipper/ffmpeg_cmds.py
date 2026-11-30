"""Build and run FFmpeg / ffprobe commands."""

import os
import subprocess
from pathlib import Path

FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"


def layout_filter(
    layout: str,
    width: int = 1080,
    height: int = 1920,
    crop_x: str | None = None,
) -> str:
    """A -filter_complex that turns any source into a `width`x`height` frame at [v]."""
    size = f"{width}:{height}"
    if layout in ("crop", "smart"):
        # Fill the frame and cut off the sides (optionally tracking the subject with `crop_x`).
        crop = f"crop={size}:x='{crop_x}':y=0" if crop_x else f"crop={size}"
        return (
            f"[0:v]scale={size}:force_original_aspect_ratio=increase,"
            f"{crop},setsar=1[v]"
        )
    if layout == "blur":
        # Whole picture in the middle, a blurred copy of it behind.
        return (
            f"[0:v]split[bgsrc][fgsrc];"
            f"[bgsrc]scale={size}:force_original_aspect_ratio=increase,"
            f"crop={size},boxblur=20:5[bg];"
            f"[fgsrc]scale={size}:force_original_aspect_ratio=decrease[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
        )
    raise ValueError(f"unknown layout {layout!r} (use 'smart', 'crop', or 'blur')")


def split_heights(height: int) -> tuple[int, int]:
    """Top and bottom panel heights, both even (yuv420p needs even sizes)."""
    top = (height // 2) // 2 * 2
    return top, height - top


def split_filter(
    width: int,
    height: int,
    top_x: str,
    bottom_x: str,
    single_x: str | None = None,
    single_ranges: list[tuple[float, float]] | None = None,
    panel_w: float | None = None,
    top_y: str = "0",
    bottom_y: str = "0",
) -> str:
    """Split-screen: two crops of the source stacked top and bottom.

    Panels are full-height crops unless `panel_w` (crop width as a share of the
    source width) is given: then each panel is that narrow, as tall as its
    aspect needs, and placed at `top_y` / `bottom_y` (a zoom-in that keeps a
    person on their own side of a side-by-side source).

    During `single_ranges` (shots where only one person is framed) a normal
    full-frame crop at `single_x` is shown on top of the stack instead.
    """
    top_h, bot_h = split_heights(height)
    singles = [r for r in (single_ranges or []) if r[1] > r[0]]
    branches = 3 if singles else 2
    parts = [f"[0:v]split={branches}" + "".join(f"[s{i}]" for i in range(branches))]
    for i, (x, y, ph) in enumerate(((top_x, top_y, top_h), (bottom_x, bottom_y, bot_h))):
        if panel_w:
            crop = f"crop=w='iw*{panel_w:.5f}':h='ow*{ph / width:.5f}':x='{x}':y='{y}'"
        else:
            # Crop width keeps the panel's aspect ratio at the source's full height.
            crop = f"crop=w='ih*{width / ph:.5f}':h=ih:x='{x}':y=0"
        parts.append(f"[s{i}]{crop},scale={width}:{ph},setsar=1[p{i}]")
    if not singles:
        parts.append("[p0][p1]vstack=inputs=2,setsar=1[v]")
        return ";".join(parts)
    parts.append("[p0][p1]vstack=inputs=2[stk]")
    size = f"{width}:{height}"
    crop = f"crop={size}:x='{single_x}':y=0" if single_x else f"crop={size}"
    parts.append(f"[s2]scale={size}:force_original_aspect_ratio=increase,{crop},setsar=1[one]")
    enable = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in singles)
    parts.append(f"[stk][one]overlay=0:0:enable='{enable}',setsar=1[v]")
    return ";".join(parts)


ORIENTATION_DIMS = {
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
    "16:9": (1920, 1080),
}


def cut_cmd(
    src: Path,
    start: float,
    end: float,
    dst: Path,
    layout: str,
    crop_x: str | None = None,
    orientation: str = "9:16",
    width: int | None = None,
    height: int | None = None,
    filter_complex: str | None = None,
) -> list[str]:
    """Cut [start, end] out of `src`, reframed to the target orientation, at near-lossless quality.

    `filter_complex` (ending in `[v]`) overrides the layout, e.g. a split-screen graph.
    """
    if width is None or height is None:
        w, h = ORIENTATION_DIMS.get(orientation, (1080, 1920))
    else:
        w, h = width, height
    graph = filter_complex or layout_filter(layout, width=w, height=h, crop_x=crop_x)
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{start:.3f}",
        "-i", str(src),
        "-t", f"{end - start:.3f}",
        "-filter_complex", graph,
        "-map", "[v]", "-map", "0:a:0",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        str(dst),
    ]


def _format_fonts_dir(fonts_dir: Path, cwd: Path | None = None) -> str:
    if cwd is not None:
        try:
            rel = os.path.relpath(fonts_dir, cwd).replace("\\", "/")
            return f"'{rel}'"
        except ValueError:
            pass
    escaped = str(fonts_dir).replace("\\", "/").replace(":", "\\:")
    return f"'{escaped}'"


LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"


def measure_loudness(src: Path, cwd: Path | None = None, pre_filter: str | None = None) -> dict | None:
    """First loudnorm pass: the input's measured loudness, or None if it can't be read."""
    import json
    import re

    af = f"{pre_filter},{LOUDNORM}:print_format=json" if pre_filter else f"{LOUDNORM}:print_format=json"
    try:
        result = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(src), "-vn",
             "-af", af, "-f", "null", "-"],
            cwd=cwd, capture_output=True, text=True, errors="replace",
        )
        blocks = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", result.stderr)
        data = json.loads(blocks[-1]) if blocks else None
        if not data or data.get("input_i") in ("-inf", "inf"):
            return None
        float(data["input_i"])
        return data
    except (OSError, ValueError, KeyError):
        return None


TARGET_LUFS = -14.0
TARGET_TP = -1.5


MAX_LEVEL_ROUNDS = 3
MAX_EXTRA_GAIN = 6.0   # dB of limiting allowed beyond the plain gain


def _gain_limit_chain(gain: float) -> str:
    limit = 10 ** ((TARGET_TP - 0.5) / 20.0)  # sample-peak limit with margin for true peak
    return f"volume={gain:.2f}dB,alimiter=limit={limit:.4f}:attack=5:release=60:level=false"


def level_audio_filter(src: Path, cwd: Path | None = None) -> str:
    """Audio filter that brings `src` to -14 LUFS with true peaks under -1.5 dB.

    Speech usually takes the gain with room to spare: one linear loudnorm pass.
    Peaky audio can't (loudnorm's dynamic mode then stops 3-4 dB short), so it
    gets gain followed by a peak limiter; the limiter costs some loudness, so
    the gain is re-measured and corrected for up to MAX_LEVEL_ROUNDS rounds.
    """
    measured = measure_loudness(src, cwd)
    if not measured:
        return LOUDNORM
    try:
        gain = TARGET_LUFS - float(measured["input_i"])
        if float(measured["input_tp"]) + gain <= TARGET_TP:
            return loudnorm_filter(measured)
    except (KeyError, TypeError, ValueError):
        return LOUDNORM
    # Limiting costs loudness, so solve for the gain (secant steps), but never push
    # more than MAX_EXTRA_GAIN past the plain gain: beyond that it audibly squashes.
    cap = gain + MAX_EXTRA_GAIN
    prev: tuple[float, float] | None = None
    for _ in range(MAX_LEVEL_ROUNDS):
        after = measure_loudness(src, cwd, pre_filter=_gain_limit_chain(gain))
        if not after:
            break
        level = float(after["input_i"])
        miss = TARGET_LUFS - level
        if abs(miss) <= 0.5 or gain >= cap:
            break
        slope = 1.0
        if prev is not None and abs(gain - prev[0]) > 1e-3:
            slope = max(0.1, min(1.0, (level - prev[1]) / (gain - prev[0])))
        prev = (gain, level)
        gain = min(cap, gain + miss / slope)
    return _gain_limit_chain(gain)


def loudnorm_filter(measured: dict | None) -> str:
    """Second loudnorm pass with measured values (linear gain); single pass without."""
    if not measured:
        return LOUDNORM
    return (
        f"{LOUDNORM}:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}"
        f":offset={measured.get('target_offset', '0')}:linear=true"
    )


def burn_cmd(
    src_name: str,
    ass_name: str,
    dst: Path,
    normalize_audio: bool = True,
    fonts_dir: Path | None = None,
    cwd: Path | None = None,
    audio_filter: str | None = None,
) -> list[str]:
    """Burn captions in. Run with cwd set to the folder holding both input files,
    so the `ass=` filter gets a bare filename (no Windows drive-letter escaping).

    `audio_filter` is `level_audio_filter(src)` (exact -14 LUFS); default single-pass loudnorm.
    """
    audio_args = (
        ["-af", audio_filter or LOUDNORM, "-ar", "44100", "-ac", "2"]
        if normalize_audio
        else []
    )
    fdir = fonts_dir if fonts_dir is not None else (FONTS_DIR if FONTS_DIR.is_dir() else None)
    if fdir is not None:
        vf = f"ass={ass_name}:fontsdir={_format_fonts_dir(fdir, cwd)}"
    else:
        vf = f"ass={ass_name}"
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", src_name,
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        *audio_args,
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(dst),
    ]


def temp_env_near(path: Path) -> dict[str, str]:
    """Environment whose TEMP/TMP is a folder on the same drive as `path`.

    Remotion and Auto-Editor write large intermediate files to the system temp
    folder (usually C:). When that drive is full the render dies with
    "No space left on device", so keep their scratch files next to the output.
    """
    tmp = Path(path).resolve().parent / "_clipper_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["TEMP"] = env["TMP"] = env["TMPDIR"] = str(tmp)
    return env


def run(cmd: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    result = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        lines = result.stderr.strip().splitlines()
        tail = "\n".join(lines[-15:])
        # Surface the real cause when it's buried above encoder statistics.
        for marker in ("No space left on device", "Permission denied"):
            if any(marker in line for line in lines) and marker not in tail:
                tail = f"{marker}\n{tail}"
        raise RuntimeError(f"{cmd[0]} failed (exit {result.returncode}):\n{tail}")


def _probe(path: Path, *args: str) -> str:
    result = subprocess.run(
        ["ffprobe", "-v", "error", *args, "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, errors="replace",
    )
    if result.returncode != 0:
        raise RuntimeError(f"cannot read {path}: {result.stderr.strip()}")
    return result.stdout.strip()


def probe_duration(path: Path) -> float:
    return float(_probe(path, "-show_entries", "format=duration"))


def has_audio(path: Path) -> bool:
    return bool(_probe(path, "-select_streams", "a", "-show_entries", "stream=index"))


def probe_fps(path: Path) -> float:
    rate = _probe(path, "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate")
    num, _, den = rate.splitlines()[0].partition("/")
    return float(num) / float(den or 1)
