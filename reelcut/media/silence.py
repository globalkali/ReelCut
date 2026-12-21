"""Remove silent gaps from a clip with Auto-Editor."""

import importlib.util
import subprocess
import sys
from pathlib import Path

from reelcut.media.ffmpeg import probe_duration, temp_env_near
from reelcut.models import Word

MIN_USABLE_SECONDS = 3.0


def auto_editor_exe() -> str:
    """Auto-Editor installed next to the running Python, else whatever is on PATH."""
    scripts = Path(sys.executable).parent
    for name in ("auto-editor.exe", "auto-editor"):
        if (scripts / name).exists():
            return str(scripts / name)
    return "auto-editor"


def auto_editor_cmd() -> list[str]:
    """Prefer `python -m auto_editor` so moved venvs never break on stale .exe shims."""
    if importlib.util.find_spec("auto_editor") is not None:
        return [sys.executable, "-m", "auto_editor"]
    return [auto_editor_exe()]


def tighten(
    src: Path,
    dst: Path,
    margin: float = 0.2,
    runner=subprocess.run,
    duration_of=probe_duration,
    min_saved: float = 0.0,
) -> Path:
    """Cut the silences out of `src`, writing `dst`.

    Returns `dst` on success. If Auto-Editor fails, writes nothing, leaves
    almost nothing, or trims less than `min_saved` seconds, returns `src` so
    the clip is still produced untightened without wasting a re-transcription.
    """
    cmd = [
        *auto_editor_cmd(), str(src),
        "--margin", f"{margin:g}sec",
        "--no-open",
        "-o", str(dst),
    ]
    try:
        result = runner(cmd, capture_output=True, text=True, errors="replace", env=temp_env_near(dst))
    except OSError as error:
        print(f"  note: silence removal skipped ({error})", file=sys.stderr)
        return src
    if result.returncode != 0 or not dst.exists():
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            reason = detail[-1] if detail else f"exit {result.returncode}"
            print(f"  note: silence removal skipped ({reason})", file=sys.stderr)
        return src
    try:
        new_dur = duration_of(dst)
        if new_dur < MIN_USABLE_SECONDS:
            return src
        if min_saved > 0 and duration_of(src) - new_dur < min_saved:
            dst.unlink(missing_ok=True)
            return src
    except (RuntimeError, ValueError):
        return src
    return dst


def parse_premiere_xml(xml_path: Path) -> list[tuple[float, float, float, float]]:
    """Parse premiere XML to [(timeline_start, timeline_end, source_in, source_out)]."""
    import xml.etree.ElementTree as ET

    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        tb_elem = root.find(".//timebase")
        timebase = float(tb_elem.text) if tb_elem is not None and tb_elem.text else 30.0
        # NTSC rates are written as timebase 30 + <ntsc>TRUE</ntsc> but really run at
        # 30000/1001 fps; ignoring that drifts captions ~0.1% (60 ms per minute).
        ntsc_elem = root.find(".//rate/ntsc")
        if ntsc_elem is not None and (ntsc_elem.text or "").strip().upper() == "TRUE":
            timebase = timebase * 1000.0 / 1001.0
        slices = []
        for clip in root.findall(".//video/track/clipitem"):
            start_elem = clip.find("start")
            end_elem = clip.find("end")
            in_elem = clip.find("in")
            out_elem = clip.find("out")
            if (
                start_elem is None
                or end_elem is None
                or in_elem is None
                or out_elem is None
                or not start_elem.text
                or not end_elem.text
                or not in_elem.text
                or not out_elem.text
            ):
                continue
            start = float(start_elem.text) / timebase
            end = float(end_elem.text) / timebase
            in_pt = float(in_elem.text) / timebase
            out_pt = float(out_elem.text) / timebase
            slices.append((start, end, in_pt, out_pt))
        return slices
    except Exception:
        return []


def get_kept_slices(
    src: Path,
    margin: float = 0.2,
    runner=subprocess.run,
) -> list[tuple[float, float, float, float]]:
    """Return [(timeline_start, timeline_end, source_in, source_out)] from Auto-Editor."""
    xml_path = src.with_suffix(".timeline.xml")
    cmd = [
        *auto_editor_cmd(),
        str(src),
        "--margin",
        f"{margin:g}sec",
        "-ex",
        "premiere",
        "-o",
        str(xml_path),
        "--no-open",
    ]
    try:
        res = runner(cmd, capture_output=True, text=True, errors="replace", env=temp_env_near(xml_path))
        if res.returncode != 0 or not xml_path.exists():
            return []
        return parse_premiere_xml(xml_path)
    except Exception:
        return []
    finally:
        if xml_path.exists():
            try:
                xml_path.unlink()
            except OSError:
                pass


def remap_words_through_cuts(
    words: list[Word],
    kept_slices: list[tuple[float, float, float, float]],
) -> list[Word]:
    """Remap words from original clip timebase to tightened timeline timebase.

    kept_slices: list of (timeline_start, timeline_end, source_in, source_out).
    Words inside removed silence are dropped. Words straddling boundaries are clamped.
    """
    if not words or not kept_slices:
        return list(words)

    remapped: list[Word] = []
    for w in words:
        for t_start, t_end, s_in, s_out in kept_slices:
            if w.end <= s_in or w.start >= s_out:
                continue
            clamped_in = max(w.start, s_in)
            clamped_out = min(w.end, s_out)
            offset = t_start - s_in
            new_start = round(clamped_in + offset, 3)
            new_end = round(clamped_out + offset, 3)
            if new_end <= new_start:
                new_end = round(new_start + 0.05, 3)
            remapped.append(
                Word(
                    text=w.text,
                    start=new_start,
                    end=new_end,
                    speaker=w.speaker,
                )
            )
            break

    return sorted(remapped, key=lambda x: x.start)


def remap_times_through_cuts(items: list[tuple], kept_slices: list[tuple[float, float, float, float]]) -> list[tuple]:
    """Move tuples whose first field is a time through the kept slices; drop removed ones."""
    out = []
    for item in items:
        t = item[0]
        for t_start, _t_end, s_in, s_out in kept_slices:
            if s_in <= t < s_out:
                out.append((round(t - s_in + t_start, 3), *item[1:]))
                break
    return out
