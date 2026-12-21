"""Automatic quality check of a rendered clip (plain checks, no AI).

One FFmpeg pass measures black and frozen frames and loudness; the rest is
computed from the caption words, the caption style and where faces land in
the output frame (from `reframe.plan_framing`). Every check returns a short
message the dashboard can show; the caption-over-face and safe-zone checks
also suggest a caption position that fixes them.
"""

import math
import re
import subprocess
from pathlib import Path

from reelcut.captions.ass import BLOCK_WIDTH, DEFAULT_POS_Y, caption_grouping
from reelcut.models import Word

TARGET_LUFS = -14.0
LUFS_TOLERANCE = 2.0
MAX_TRUE_PEAK = -1.0
FIRST_WORD_LEAD = 0.08        # a first word starting earlier than this is probably clipped
LAST_WORD_TAIL = 0.05
FACE_OVERLAP_SHARE = 0.25     # caption over a face in more than this share of the clip
FACE_OVERLAP_AREA = 0.2       # ...where "over" means covering 20% of the face box
FACE_CUT_SHARE = 0.25         # main face more than a quarter outside the frame this often
MIN_FREEZE_SECONDS = 1.0
SAFE_TOP = 0.10               # TikTok / Reels / Shorts top bar
SAFE_BOTTOM = 0.80            # caption, username and music row
SAFE_RIGHT = 0.86             # like / comment / share buttons...
SAFE_RIGHT_BAND = (0.45, 0.80)  # ...in this vertical band

CAPTION_POSITIONS = [("bottom", 70.0), ("middle", 50.0), ("top", 18.0)]


# ---------------------------------------------------------------------------
# Media measurements (one FFmpeg pass)
# ---------------------------------------------------------------------------

def parse_media_log(log: str) -> dict:
    black = [(float(a), float(b)) for a, b in re.findall(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)", log)]
    starts = [float(v) for v in re.findall(r"freeze_start:\s*([\d.]+)", log)]
    ends = [float(v) for v in re.findall(r"freeze_end:\s*([\d.]+)", log)]
    freeze = [(a, ends[i] if i < len(ends) else None) for i, a in enumerate(starts)]
    lufs = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", log)
    peak = re.findall(r"Peak:\s*(-?[\d.]+|-inf)\s*dBFS", log)
    return {
        "black": black,
        "freeze": freeze,  # end None = frozen until the end of the clip
        "lufs": float(lufs[-1]) if lufs else None,
        "peak": (float(peak[-1]) if peak and peak[-1] != "-inf" else None),
    }


def measure_media(video: Path) -> dict:
    """Black/frozen frame ranges, integrated loudness (LUFS) and true peak (dBFS)."""
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(video),
        "-vf", f"blackdetect=d=0.1:pix_th=0.10,freezedetect=n=-60dB:d={MIN_FREEZE_SECONDS}",
        "-af", "ebur128=peak=true",
        "-f", "null", "-",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    except OSError:
        return {}
    if result.returncode != 0:
        return {}
    return parse_media_log(result.stderr)


# ---------------------------------------------------------------------------
# Caption geometry
# ---------------------------------------------------------------------------

def caption_rect(style: dict | None, width: int, height: int) -> tuple[float, float, float, float]:
    """Approximate caption block (x0, y0, x1, y1), normalized to the frame.

    Same anchor rules as captions.build_ass / CaptionLayer; the height assumes
    the longest caption (max characters) wrapped at the block width.
    """
    s = style or {}
    font_px = float(s.get("font_size") or 88) * min(width, height) / 1080.0
    valign = str(s.get("valign") or s.get("position") or "bottom").lower()
    if valign not in DEFAULT_POS_Y:
        valign = "bottom"
    pos_x = float(s["pos_x"]) if s.get("pos_x") is not None else 50.0
    pos_y = float(s["pos_y"]) if s.get("pos_y") is not None else DEFAULT_POS_Y[valign]
    _, max_chars = caption_grouping(s)
    block_px = BLOCK_WIDTH * width
    text_px = min(block_px, max_chars * 0.62 * font_px)
    # Single-line styles shrink the text to fit instead of wrapping.
    lines = 1 if s.get("lines") == 1 else max(1, math.ceil(max_chars * 0.62 * font_px / block_px))
    h = lines * font_px * 1.25 / height
    w = text_px / width
    align = str(s.get("align") or "center").lower()
    cx = pos_x / 100.0
    if align == "left":
        x0 = cx - BLOCK_WIDTH / 2
    elif align == "right":
        x0 = cx + BLOCK_WIDTH / 2 - w
    else:
        x0 = cx - w / 2
    y = pos_y / 100.0
    y0 = {"top": y, "middle": y - h / 2}.get(valign, y - h)
    return (round(x0, 4), round(y0, 4), round(x0 + w, 4), round(y0 + h, 4))


def _overlap_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return w * h if w > 0 and h > 0 else 0.0


def face_overlap_share(faces: list[tuple], rect: tuple[float, float, float, float]) -> float:
    """Share of sampled moments where the caption covers part of a face."""
    by_t: dict[float, bool] = {}
    for t, x, y, w, h in faces:
        if w <= 0 or h <= 0:
            continue
        covered = _overlap_area((x, y, x + w, y + h), rect) / (w * h) >= FACE_OVERLAP_AREA
        by_t[t] = by_t.get(t, False) or covered
    return sum(by_t.values()) / len(by_t) if by_t else 0.0


def safe_zone_problem(rect: tuple[float, float, float, float], orientation: str) -> str | None:
    if orientation != "9:16":
        return None
    x0, y0, x1, y1 = rect
    if y1 > SAFE_BOTTOM:
        return "Captions sit low, where TikTok/Reels show the description and music row."
    if y0 < SAFE_TOP:
        return "Captions sit under the app's top bar."
    if x1 > SAFE_RIGHT and y1 > SAFE_RIGHT_BAND[0] and y0 < SAFE_RIGHT_BAND[1]:
        return "Captions run under the like/comment/share buttons."
    return None


def suggest_caption_position(
    faces: list[tuple], style: dict | None, width: int, height: int, orientation: str
) -> dict | None:
    """A {valign, pos_y} that keeps captions off faces and inside the safe zone, or None
    if the current position is already fine (or nothing is better)."""
    s = dict(style or {})
    current = caption_rect(s, width, height)
    cur_share = face_overlap_share(faces, current)
    if cur_share <= FACE_OVERLAP_SHARE and not safe_zone_problem(current, orientation):
        return None
    best, best_key = None, None
    for valign, pos_y in CAPTION_POSITIONS:
        rect = caption_rect({**s, "valign": valign, "pos_y": pos_y}, width, height)
        unsafe = 1 if safe_zone_problem(rect, orientation) else 0
        key = (unsafe, round(face_overlap_share(faces, rect), 2))
        if best_key is None or key < best_key:
            best, best_key = {"valign": valign, "pos_y": pos_y}, key
    current_key = (1 if safe_zone_problem(current, orientation) else 0, round(cur_share, 2))
    if best is None or best_key >= current_key:
        return None
    return best


# ---------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------

def _check(cid: str, label: str, ok: bool, message: str, at: float | None = None, fix: dict | None = None) -> dict:
    out = {"id": cid, "label": label, "ok": ok, "message": message}
    if at is not None:
        out["at"] = round(at, 2)
    if fix:
        out["fix"] = fix
    return out


def evaluate(
    media: dict,
    duration: float,
    words: list[Word],
    faces: list[tuple],
    style: dict | None,
    width: int,
    height: int,
    orientation: str = "9:16",
) -> dict:
    checks: list[dict] = []

    # 1. Black or frozen picture at the start or end.
    if media:
        problems = []
        for a, b in media.get("black", []):
            if a <= 0.05:
                problems.append((a, f"Black picture at the start ({b - a:.1f}s)."))
            elif b >= duration - 0.1:
                problems.append((a, f"Black picture at the end ({b - a:.1f}s)."))
        for a, b in media.get("freeze", []):
            end = duration if b is None else b
            if a <= 0.05:
                problems.append((a, f"Picture frozen at the start ({end - a:.1f}s)."))
            elif end >= duration - 0.1:
                problems.append((a, f"Picture frozen at the end ({end - a:.1f}s)."))
        checks.append(_check(
            "picture", "Clean start and end", not problems,
            problems[0][1] if problems else "No black or frozen frames at the edges.",
            problems[0][0] if problems else None,
        ))

    # 2. Words cut off at the edges.
    spoken = [w for w in words if w.text.strip()]
    if spoken:
        msgs = []
        if spoken[0].start < FIRST_WORD_LEAD:
            msgs.append(f"The first word (“{spoken[0].text}”) starts right at the cut and may be clipped.")
        if duration - spoken[-1].end < LAST_WORD_TAIL:
            msgs.append(f"The last word (“{spoken[-1].text}”) runs into the end and may be cut off.")
        checks.append(_check(
            "edges", "Words not clipped", not msgs, " ".join(msgs) or "Speech starts and ends cleanly.",
            0.0 if msgs and spoken[0].start < FIRST_WORD_LEAD else (spoken[-1].end if msgs else None),
        ))

    # 3. Captions covering a face.
    rect = caption_rect(style, width, height)
    if faces:
        share = face_overlap_share(faces, rect)
        fix = suggest_caption_position(faces, style, width, height, orientation) if share > FACE_OVERLAP_SHARE else None
        checks.append(_check(
            "caption_face", "Captions clear of faces", share <= FACE_OVERLAP_SHARE,
            (f"Captions cover a face {share:.0%} of the time."
             + (f" Moving them to the {fix['valign']} fixes it." if fix else ""))
            if share > FACE_OVERLAP_SHARE else "Captions don't cover anyone's face.",
            fix={"style": fix} if fix else None,
        ))

    # 4. Faces cut by the frame edge.
    if faces:
        by_t: dict[float, bool] = {}
        first_cut = None
        for t, x, y, w, h in faces:
            if w < 0.08:
                continue
            outside = max(0.0, -x) + max(0.0, x + w - 1.0)
            cut = outside > 0.25 * w
            by_t[t] = by_t.get(t, False) or cut
            if cut and first_cut is None:
                first_cut = t
        share = sum(by_t.values()) / len(by_t) if by_t else 0.0
        checks.append(_check(
            "face_cut", "Faces fully in frame", share <= FACE_CUT_SHARE,
            f"A face is cut by the frame edge {share:.0%} of the time. Try the Split screen or Whole picture layout."
            if share > FACE_CUT_SHARE else "Faces stay inside the frame.",
            first_cut if share > FACE_CUT_SHARE else None,
        ))

    # 5. Loudness.
    lufs, peak = media.get("lufs") if media else None, media.get("peak") if media else None
    if lufs is not None:
        ok = abs(lufs - TARGET_LUFS) <= LUFS_TOLERANCE and (peak is None or peak <= MAX_TRUE_PEAK)
        msg = f"{lufs:.1f} LUFS" + (f", peak {peak:.1f} dB" if peak is not None else "")
        checks.append(_check(
            "loudness", "Loudness", ok,
            f"{msg}: on target for TikTok/Reels/Shorts." if ok
            else f"{msg}. Target is {TARGET_LUFS:.0f} LUFS with peaks under {MAX_TRUE_PEAK:.0f} dB.",
        ))

    # 6. Platform safe zone.
    problem = safe_zone_problem(rect, orientation)
    if orientation == "9:16":
        fix = suggest_caption_position(faces, style, width, height, orientation) if problem else None
        checks.append(_check(
            "safe_zone", "Inside the app's safe zone", problem is None,
            problem or "Captions are clear of the app's buttons and bars.",
            fix={"style": fix} if fix else None,
        ))

    # 7. Caption timing.
    bad = [w for w in spoken if w.start < -0.05 or w.end < w.start or w.start > duration + 0.05]
    if spoken:
        checks.append(_check(
            "timing", "Captions in sync", not bad,
            f"{len(bad)} caption word(s) fall outside the clip; re-cut the clip to rebuild timing."
            if bad else "Every caption word lands inside the clip.",
            bad[0].start if bad else None,
        ))
    else:
        checks.append(_check("timing", "Captions in sync", False, "This clip has no caption words."))

    passed = sum(1 for c in checks if c["ok"])
    return {"passed": passed, "total": len(checks), "checks": checks}


def inspect_clip(
    video: Path,
    duration: float,
    words: list[Word],
    faces: list[tuple],
    style: dict | None,
    width: int,
    height: int,
    orientation: str = "9:16",
) -> dict:
    return evaluate(measure_media(video), duration, words, faces, style, width, height, orientation)
