"""Speaker-aware per-shot reframing for any output orientation.

Splits each clip on its scene cuts so the crop snaps cleanly on hard cuts
(never panning across a cut). `faces.py` measures faces and mouth movement;
in a shot with two people who don't fit in one crop, the crop follows whoever
is talking (hard switches on turn boundaries, held at least 1.5 s), or the
clip becomes a split-screen. Shots without faces fall back to visual saliency.
"""

import math
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

from reelcut.models import Word
from reelcut.framing.speakers import (
    FaceObs,
    FrameSample,
    Track,
    active_segments,
    link_tracks,
    map_speakers,
    prominent_tracks,
    seen_together,
    speaker_shares,
    speech_turns,
)

MIN_SHOT_SLIVER = 0.25       # ignore cuts closer than this to shot/clip edges
SHORT_SHOT_SECONDS = 3.0     # shots at or under this stay locked to one steady x
DEADZONE = 0.07              # ignore tiny horizontal shifts smaller than 7% of frame width
MAX_PAN_SPEED = 0.22         # max pan speed in frame-widths per second
MIN_FACE_SCORE = 0.55
MIN_FACE_WIDTH = 0.025


def clamp_center(center: float, crop_frac: float) -> float:
    """Clamp normalized subject center so the crop window stays inside [0, 1]."""
    half = min(0.5, max(0.0, crop_frac / 2.0))
    return max(half, min(1.0 - half, center))


def shot_ranges(duration: float, relative_cuts: list[float]) -> list[tuple[float, float]]:
    """Split [0, duration] into clean shot intervals using internal cut times."""
    if duration <= 0:
        return []
    points = [0.0]
    for c in sorted(relative_cuts):
        if c - points[-1] >= MIN_SHOT_SLIVER and duration - c >= MIN_SHOT_SLIVER:
            points.append(round(c, 3))
    points.append(round(duration, 3))
    return list(zip(points, points[1:]))


def pick_face_x(
    faces: list[tuple[float, float, float, float, float]], crop_frac: float
) -> float | None:
    """Choose the best normalized horizontal center from normalized face boxes.

    Each face is `(x, y, w, h, score)` in [0, 1]. When two prominent faces fit
    comfortably inside the 9:16 crop width, frames both; otherwise frames the
    most prominent face instead of slicing both characters in half.
    """
    valid = [f for f in faces if f[4] >= MIN_FACE_SCORE and f[2] >= MIN_FACE_WIDTH]
    if not valid:
        return None

    valid.sort(key=lambda f: f[2] * f[3] * (f[4] ** 2), reverse=True)
    primary = valid[0]
    p_area = primary[2] * primary[3]

    if len(valid) >= 2:
        secondary = valid[1]
        s_area = secondary[2] * secondary[3]
        if secondary[4] >= 0.60 and s_area >= 0.35 * p_area:
            left = min(primary[0], secondary[0])
            right = max(primary[0] + primary[2], secondary[0] + secondary[2])
            if right - left <= crop_frac * 0.88:
                return clamp_center((left + right) / 2.0, crop_frac)

    return clamp_center(primary[0] + primary[2] / 2.0, crop_frac)


def smooth_shot_positions(
    samples: list[tuple[float, float]],
    shot_start: float,
    shot_end: float,
    deadzone: float = DEADZONE,
    max_pan_speed: float = MAX_PAN_SPEED,
) -> list[tuple[float, float, float, float]]:
    """Turn raw `(t, x_frac)` samples for one shot into steady or smoothly panning segments.

    Returns `(t0, t1, x0, x1)` tuples covering `[shot_start, shot_end]`.
    """
    if not samples:
        return [(shot_start, shot_end, 0.5, 0.5)]

    ordered = sorted(samples, key=lambda s: s[0])
    xs = [x for _, x in ordered]
    duration = shot_end - shot_start

    if len(ordered) == 1 or duration <= SHORT_SHOT_SECONDS or (max(xs) - min(xs)) <= deadzone:
        cx = round(median(xs), 4)
        return [(shot_start, shot_end, cx, cx)]

    # 3-point median filter kills single-frame detector blips.
    med_xs: list[float] = []
    for i in range(len(xs)):
        lo = max(0, i - 1)
        hi = min(len(xs), i + 2)
        med_xs.append(median(xs[lo:hi]))

    # Apply deadzone + pan speed limit so the camera feels intentional, not twitchy.
    times = [t for t, _ in ordered]
    clamped = [med_xs[0]]
    for i in range(1, len(med_xs)):
        prev = clamped[-1]
        target = med_xs[i]
        if abs(target - prev) <= deadzone / 2.0:
            clamped.append(prev)
            continue
        dt = max(0.05, times[i] - times[i - 1])
        max_step = max_pan_speed * dt
        delta = max(-max_step, min(max_step, target - prev))
        clamped.append(prev + delta)

    if max(clamped) - min(clamped) <= deadzone / 2.0:
        cx = round(median(clamped), 4)
        return [(shot_start, shot_end, cx, cx)]

    # Build piecewise linear segments covering the full shot.
    knots: list[tuple[float, float]] = [(shot_start, clamped[0])]
    for t, x in zip(times, clamped):
        if t > shot_start + 0.05 and t < shot_end - 0.05:
            knots.append((t, x))
    knots.append((shot_end, clamped[-1]))

    segments: list[tuple[float, float, float, float]] = []
    for (t0, x0), (t1, x1) in zip(knots, knots[1:]):
        if t1 - t0 < 0.05:
            continue
        x0r, x1r = round(x0, 4), round(x1, 4)
        if segments and abs(segments[-1][2] - segments[-1][3]) < 1e-4 and abs(x0r - x1r) < 1e-4 and abs(segments[-1][3] - x0r) < 1e-4:
            prev_t0, _, prev_x0, _ = segments[-1]
            segments[-1] = (prev_t0, t1, prev_x0, x1r)
        else:
            segments.append((t0, t1, x0r, x1r))
    return segments or [(shot_start, shot_end, round(clamped[0], 4), round(clamped[0], 4))]


def _pos_expr(t0: float, t1: float, x0: float, x1: float) -> str:
    if abs(x1 - x0) < 1e-4 or t1 <= t0:
        return f"max(0,min(iw-ow,iw*{x0:.4f}-ow/2))"
    slope = (x1 - x0) / (t1 - t0)
    center = f"({x0:.4f}+({slope:.5f})*(t-{t0:.3f}))"
    return f"max(0,min(iw-ow,iw*{center}-ow/2))"


def crop_x_expression(segments: list[tuple[float, float, float, float]]) -> str:
    """Turn `(t0, t1, x0, x1)` segments into an FFmpeg `crop` `x` expression."""
    if not segments:
        return "(iw-ow)/2"
    expr = _pos_expr(*segments[-1])
    for seg in reversed(segments[:-1]):
        t1 = seg[1]
        expr = f"if(lt(t,{t1:.3f}),{_pos_expr(*seg)},{expr})"
    return expr


def _saliency_x(frame_bgr, crop_frac: float) -> float:
    """Fallback subject center using upper-frame edge energy + mild center bias."""
    import cv2
    import numpy as np

    h, w = frame_bgr.shape[:2]
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    # Focus on upper 75% so floors/roads/subtitles do not dominate.
    roi = gray[: max(1, int(h * 0.75)), :]
    gx = cv2.Sobel(roi, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(roi, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    col_energy = mag.mean(axis=0)
    total = float(col_energy.sum())
    if total <= 1e-6:
        return 0.5

    # Mild Gaussian center bias prevents flat/empty frames from drifting to edges.
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
    prior = 0.7 + 0.3 * np.exp(-((xs - 0.5) ** 2) / (2 * 0.28 ** 2))
    weighted = col_energy * prior

    win = max(1, int(round(w * crop_frac)))
    if win >= w:
        return 0.5
    cumsum = np.concatenate(([0.0], np.cumsum(weighted)))
    window_sums = cumsum[win:] - cumsum[:-win]
    best_left = int(np.argmax(window_sums))
    center = (best_left + win / 2.0) / w
    return clamp_center(center, crop_frac)


# ---------------------------------------------------------------------------
# Speaker-aware framing plan
# ---------------------------------------------------------------------------

FRAMED_LAYOUTS = ("auto", "smart", "split", "crop", "blur")
SPLIT_MIN_TWO_SHOT = 0.5      # split only if two people share the frame this much of the clip
SPLIT_MIN_SHARE = 0.2         # ...and each of two speakers has at least this share of the talk
SPLIT_FAST_TURN = 3.0         # ...and turns are this short on average (rapid back-and-forth)
PAIR_MIN_TOGETHER = 0.5       # two tracks are two people only if on screen together this often
SEAM_MIN_RATIO = 4.0          # a side-by-side join is this many times stronger than nearby edges
SEAM_MIN_SHARE = 0.6          # ...and the strongest edge in this share of the shot's frames
SEAM_SEARCH = (0.2, 0.8)      # where to look for the join, as a share of the width
PANEL_FACE_Y = 0.42           # in a zoomed split panel, put the face centre this far down


@dataclass
class ShotPlan:
    start: float
    end: float
    tracks: list[Track]       # prominent tracks, most prominent first
    mapping: dict[int, int]   # speaker -> index into tracks
    two_shot: bool            # two people who don't fit in one crop
    seam: float | None = None # x of a side-by-side join between the two people (composite source)


@dataclass
class Framing:
    layout: str                                            # what was used: smart|split|crop|blur
    filter: str | None                                     # filter_complex ending in [v]; None = plain layout
    faces: list[tuple[float, float, float, float, float]] = field(default_factory=list)
    # ^ (t, x, y, w, h) of each visible face, normalized to the OUTPUT frame, clip-relative t


def _fits_together(tracks: list[Track], crop_frac: float) -> bool:
    left = min(t.left for t in tracks)
    right = max(t.right for t in tracks)
    return right - left <= crop_frac * 0.88


def _samples_for_shot(samples: list[FrameSample], s0: float, s1: float) -> list[FrameSample]:
    inside = [s for s in samples if s0 <= s.t < s1]
    if inside or not samples:
        return inside
    mid = (s0 + s1) / 2.0
    nearest = min(samples, key=lambda s: abs(s.t - mid))
    return [FrameSample(mid, nearest.faces, nearest.saliency_x)]


def find_seam(
    samples: list[FrameSample], between: tuple[float, float] | None = None
) -> float | None:
    """x (0-1) of a hard vertical join that stays put through the shot, or None.

    Many podcast uploads are already edited as two camera shots side by side.
    The join is the strongest edge in nearly every frame, at the same column.
    `between` limits the search to that x range (the gap between two faces:
    a join never runs through a face, but a laptop or mic-stand edge can).
    """
    import numpy as np

    profiles = [s.edges for s in samples if s.edges is not None and len(s.edges) > 10]
    if len(profiles) < 3 or len({len(p) for p in profiles}) != 1:
        return None
    n = len(profiles[0])
    # Column i is the step between pixels i and i+1, i.e. at x = (i + 1) / (n + 1).
    a, b = SEAM_SEARCH
    if between is not None:
        a, b = max(a, between[0]), min(b, between[1])
    lo, hi = max(0, math.ceil(a * (n + 1) - 1)), min(n, math.floor(b * (n + 1) - 1) + 1)
    if hi - lo < 1:
        return None
    avg = np.mean(profiles, axis=0)
    x = lo + int(np.argmax(avg[lo:hi]))
    if avg[x] < SEAM_MIN_RATIO:
        return None
    share = sum(abs(lo + int(np.argmax(p[lo:hi])) - x) <= 1 for p in profiles) / len(profiles)
    if share < SEAM_MIN_SHARE:
        return None
    return round((x + 1) / (n + 1), 4)


def _face_gap(left: Track, right: Track) -> tuple[float, float]:
    """x range between the left person's face and the right person's (outliers ignored)."""
    rights = sorted(o.x + o.w for o in left.obs)
    lefts = sorted(o.x for o in right.obs)
    return rights[int(0.9 * (len(rights) - 1))], lefts[int(0.1 * (len(lefts) - 1))]


def _best_pair(tracks: list[Track]) -> tuple[Track, Track] | None:
    """The most prominent two tracks that are on screen together (most prominent first)."""
    top = tracks[:4]
    for i in range(len(top)):
        for j in range(i + 1, len(top)):
            if seen_together(top[i], top[j]) >= PAIR_MIN_TOGETHER:
                return top[i], top[j]
    return None


def panel_regions(panel_frac: float, seams: list[float]):
    """Split-panel crop width and each panel's allowed source range.

    Returns `(panel_w, regions)`: `panel_w` is the crop width as a share of the
    source width (narrower than `panel_frac` when a person's side of a seam is
    narrower, so the panel zooms in instead of showing the other camera), and
    `regions(seam)` gives `((lo, hi) left person, (lo, hi) right person)`.
    """
    pw = panel_frac
    for sx in seams:
        pw = min(pw, sx, 1.0 - sx)

    def regions(seam: float | None):
        if seam is None:
            return (0.0, 1.0), (0.0, 1.0)
        return (0.0, seam), (seam, 1.0)

    return pw, regions


def plan_shots(
    samples: list[FrameSample],
    duration: float,
    rel_cuts: list[float],
    turns: list[tuple[float, float, int | None]],
    crop_frac: float,
) -> list[ShotPlan]:
    plans = []
    for s0, s1 in shot_ranges(duration, rel_cuts):
        shot_samples = _samples_for_shot(samples, s0, s1)
        lo = min((s.t for s in shot_samples), default=s0)
        tracks = prominent_tracks(link_tracks(shot_samples, min(s0, lo), s1 + 1e-6))
        shot_turns = [(max(a, s0), min(b, s1), sp) for a, b, sp in turns if b > s0 and a < s1]
        pair = _best_pair(tracks)
        two = pair is not None and not _fits_together(list(pair), crop_frac)
        seam = None
        if two:
            tracks = list(pair)
            left, right = sorted(tracks, key=lambda t: t.cx)
            seam = find_seam(shot_samples, _face_gap(left, right))
        mapping = map_speakers(tracks, shot_turns) if two else {}
        plans.append(ShotPlan(s0, s1, tracks, mapping, two, seam))
    return plans


def _clamp_region(center: float, crop_frac: float, region: tuple[float, float]) -> float:
    lo, hi = region
    if hi - lo <= crop_frac:
        return clamp_center((lo + hi) / 2.0, crop_frac)
    return max(lo + crop_frac / 2.0, min(hi - crop_frac / 2.0, clamp_center(center, crop_frac)))


def _side(track: Track, plan: ShotPlan) -> tuple[float, float]:
    """The part of the source this person's crop may use (their side of a seam)."""
    if plan.seam is None:
        return (0.0, 1.0)
    return (0.0, plan.seam) if track.cx < plan.seam else (plan.seam, 1.0)


def _track_positions(
    track: Track, a: float, b: float, crop_frac: float, region: tuple[float, float] = (0.0, 1.0)
) -> list[tuple[float, float, float, float]]:
    pts = [(o.t, _clamp_region(o.cx, crop_frac, region)) for o in track.obs if a <= o.t < b]
    if not pts:
        pts = [((a + b) / 2.0, _clamp_region(track.cx, crop_frac, region))]
    return smooth_shot_positions(pts, a, b)


def _panel_top(track: Track, a: float, b: float, zoom_h: float) -> float:
    """Top of a zoomed panel crop (share of source height) that keeps the face in view."""
    if zoom_h >= 0.999:
        return 0.0
    ys = [o.cy for o in track.obs if a <= o.t < b] or [o.cy for o in track.obs]
    return round(max(0.0, min(1.0 - zoom_h, median(ys) - PANEL_FACE_Y * zoom_h)), 4)


def crop_y_expression(segments: list[tuple[float, float, float]]) -> str:
    """`(t0, t1, top)` segments (top as a share of source height) -> crop `y` expression."""
    if not segments or all(abs(s[2]) < 1e-4 for s in segments):
        return "0"
    expr = f"ih*{segments[-1][2]:.4f}"
    for t0, t1, top in reversed(segments[:-1]):
        expr = f"if(lt(t,{t1:.3f}),ih*{top:.4f},{expr})"
    return expr


def single_segments(
    plan: ShotPlan,
    samples: list[FrameSample],
    turns: list[tuple[float, float, int | None]],
    crop_frac: float,
) -> list[tuple[float, float, float, float]]:
    """Crop path for one shot: follow the active speaker in a two-shot, else as before."""
    s0, s1 = plan.start, plan.end
    if plan.two_shot:
        shot_turns = [(max(a, s0), min(b, s1), sp) for a, b, sp in turns if b > s0 and a < s1]
        out = []
        for a, b, j in active_segments(plan.tracks, shot_turns, plan.mapping, s0, s1):
            tr = plan.tracks[j]
            out.extend(_track_positions(tr, a, b, crop_frac, _side(tr, plan)))
        return out
    raw: list[tuple[float, float]] = []
    for s in _samples_for_shot(samples, s0, s1):
        faces = [(f.x, f.y, f.w, f.h, f.score) for f in s.faces]
        x = pick_face_x(faces, crop_frac)
        raw.append((min(max(s.t, s0), s1), x if x is not None else clamp_center(s.saliency_x, crop_frac)))
    return smooth_shot_positions(raw, s0, s1)


def choose_layout(
    plans: list[ShotPlan],
    turns: list[tuple[float, float, int | None]],
    duration: float,
    split_possible: bool,
) -> str:
    """Auto layout: split-screen for rapid two-person back-and-forth in wide shots, else smart."""
    if not split_possible or duration <= 0:
        return "smart"
    two = sum(p.end - p.start for p in plans if p.two_shot)
    if two < SPLIT_MIN_TWO_SHOT * duration:
        return "smart"
    shares = speaker_shares(turns)
    if sum(1 for v in shares.values() if v >= SPLIT_MIN_SHARE) < 2:
        return "smart"
    # Average length of uninterrupted runs by one speaker.
    runs: list[float] = []
    for a, b, s in turns:
        if s is None:
            continue
        if runs and runs[-1][1] == s:
            runs[-1] = (runs[-1][0] + (b - a), s)
        else:
            runs.append((b - a, s))
    if len(runs) < 3:
        return "smart"
    avg = sum(r[0] for r in runs) / len(runs)
    return "split" if avg <= SPLIT_FAST_TURN else "smart"


def center_at(segments: list[tuple[float, float, float, float]], t: float) -> float:
    for t0, t1, x0, x1 in segments:
        if t0 <= t < t1:
            return x0 if t1 <= t0 else x0 + (x1 - x0) * (t - t0) / (t1 - t0)
    return segments[-1][3] if segments else 0.5


def _map_box(f: FaceObs, left: float, frac_x: float, top: float, frac_y: float):
    """Source-normalized box -> output-normalized box for a crop window, or None if not visible."""
    x = (f.x - left) / frac_x
    y = (f.y - top) / frac_y
    w, h = f.w / frac_x, f.h / frac_y
    if x + w <= 0 or x >= 1 or y + h <= 0 or y >= 1:
        return None
    return (round(x, 4), round(y, 4), round(w, 4), round(h, 4))


def output_faces(
    samples: list[FrameSample],
    layout: str,
    src_ratio: float,
    width: int,
    height: int,
    single: list[tuple[float, float, float, float]] | None = None,
    split_shots: list[tuple[float, float]] | None = None,
    top_segs: list[tuple[float, float, float, float]] | None = None,
    bottom_segs: list[tuple[float, float, float, float]] | None = None,
    panel_w: float | None = None,
    top_ys: list[tuple[float, float, float]] | None = None,
    bottom_ys: list[tuple[float, float, float]] | None = None,
) -> list[tuple[float, float, float, float, float]]:
    """Where faces land in the output frame, per sample (used by the quality check)."""
    target = width / height
    out = []
    top_h = (height // 2) // 2 * 2
    for s in samples:
        faces = [f for f in s.faces if f.score >= 0.55 and f.w >= 0.025]
        in_split = split_shots and any(a <= s.t < b for a, b in split_shots)
        for f in faces:
            if in_split:
                full = min(1.0, (width / top_h) / src_ratio)
                pf = min(full, panel_w) if panel_w else full
                zh = pf / full
                for segs, ys, y0, ph in ((top_segs, top_ys, 0.0, top_h / height),
                                         (bottom_segs, bottom_ys, top_h / height, 1 - top_h / height)):
                    c = center_at(segs or [], s.t)
                    left = max(0.0, min(1.0 - pf, c - pf / 2.0))
                    top = next((y for a, b, y in (ys or []) if a <= s.t < b), 0.0)
                    box = _map_box(f, left, pf, top, zh)
                    if box:
                        out.append((s.t, box[0], round(y0 + box[1] * ph, 4), box[2], round(box[3] * ph, 4)))
                continue
            if layout == "blur":
                # Whole picture fitted inside the frame.
                if src_ratio >= target:
                    vis_h = target / src_ratio
                    box = (f.x, (1 - vis_h) / 2 + f.y * vis_h, f.w, f.h * vis_h)
                else:
                    vis_w = src_ratio / target
                    box = ((1 - vis_w) / 2 + f.x * vis_w, f.y, f.w * vis_w, f.h)
                out.append((s.t, *(round(v, 4) for v in box)))
                continue
            if src_ratio > target:
                frac = target / src_ratio
                c = center_at(single, s.t) if single else 0.5
                left = max(0.0, min(1.0 - frac, c - frac / 2.0))
                box = _map_box(f, left, frac, 0.0, 1.0)
            else:
                frac = src_ratio / target
                box = _map_box(f, 0.0, 1.0, (1 - frac) / 2.0, frac)
            if box:
                out.append((s.t, *box))
    return out


def plan_framing(
    video: Path,
    start: float,
    end: float,
    cuts: list[float],
    words: list[Word] | None = None,
    layout: str = "auto",
    width: int = 1080,
    height: int = 1920,
) -> Framing:
    """Decide the crop for `[start, end]` and build its FFmpeg filter graph.

    `layout` is auto|smart|split|crop|blur. Any analysis failure falls back to a
    plain centre crop (or the plain layout) so the clip is always produced.
    """
    from reelcut.framing.faces import sample_faces
    from reelcut.media.ffmpeg import layout_filter, split_filter

    duration = end - start
    plain = "crop" if layout in ("auto", "smart", "split") else layout
    if duration <= 0:
        return Framing(plain, None)
    rel_cuts = [c - start for c in cuts if start < c < end]
    target = width / height

    from reelcut.framing.faces import probe_size

    size = probe_size(video)
    if size is None:
        return Framing(plain, None)
    src_ratio = size[0] / size[1]
    crop_frac = min(1.0, target / src_ratio)
    try:
        analysed = sample_faces(video, start, end, rel_cuts, crop_frac, saliency=_saliency_x)
    except Exception:
        analysed = None
    if analysed is None:
        return Framing(plain, None)
    samples, _ = analysed
    turns = speech_turns(words or [], start, 0.0, duration)

    if layout in ("crop", "blur"):
        return Framing(layout, None, output_faces(samples, layout, src_ratio, width, height))

    can_crop = src_ratio > target * 1.05
    if not can_crop:
        # Source already as narrow as the output: nothing to track horizontally.
        return Framing("crop", None, output_faces(samples, "crop", src_ratio, width, height))

    plans = plan_shots(samples, duration, rel_cuts, turns, crop_frac)
    top_h = (height // 2) // 2 * 2
    panel_frac = (width / top_h) / src_ratio
    split_possible = height > width and panel_frac <= 0.95
    chosen = layout
    if layout == "auto":
        chosen = choose_layout(plans, turns, duration, split_possible)
    if chosen == "split" and not (split_possible and any(p.two_shot for p in plans)):
        chosen = "smart"

    single: list[tuple[float, float, float, float]] = []
    for p in plans:
        single.extend(single_segments(p, samples, turns, crop_frac))
    single_x = crop_x_expression(single)

    if chosen == "smart":
        graph = layout_filter("smart", width=width, height=height, crop_x=single_x)
        return Framing("smart", graph, output_faces(samples, "smart", src_ratio, width, height, single=single))

    # Split: two-shots get stacked panels (left person on top); other shots use the single crop.
    # On a side-by-side source each panel stays on its person's side of the join (zooming in).
    pw, regions = panel_regions(panel_frac, [p.seam for p in plans if p.two_shot and p.seam is not None])
    zoom_h = pw / panel_frac
    top_segs: list[tuple[float, float, float, float]] = []
    bottom_segs: list[tuple[float, float, float, float]] = []
    top_ys: list[tuple[float, float, float]] = []
    bottom_ys: list[tuple[float, float, float]] = []
    split_shots: list[tuple[float, float]] = []
    single_ranges: list[tuple[float, float]] = []
    for p in plans:
        if p.two_shot:
            upper, lower = sorted(p.tracks[:2], key=lambda t: t.cx)
            left_side, right_side = regions(p.seam)
            top_segs.extend(_track_positions(upper, p.start, p.end, pw, left_side))
            bottom_segs.extend(_track_positions(lower, p.start, p.end, pw, right_side))
            top_ys.append((p.start, p.end, _panel_top(upper, p.start, p.end, zoom_h)))
            bottom_ys.append((p.start, p.end, _panel_top(lower, p.start, p.end, zoom_h)))
            split_shots.append((p.start, p.end))
        else:
            top_segs.append((p.start, p.end, 0.5, 0.5))
            bottom_segs.append((p.start, p.end, 0.5, 0.5))
            top_ys.append((p.start, p.end, 0.0))
            bottom_ys.append((p.start, p.end, 0.0))
            single_ranges.append((p.start, p.end))
    zoomed = zoom_h < 0.999
    graph = split_filter(
        width, height,
        crop_x_expression(top_segs), crop_x_expression(bottom_segs),
        single_x=single_x, single_ranges=single_ranges,
        panel_w=pw if zoomed else None,
        top_y=crop_y_expression(top_ys) if zoomed else "0",
        bottom_y=crop_y_expression(bottom_ys) if zoomed else "0",
    )
    faces = output_faces(samples, "smart", src_ratio, width, height, single=single,
                         split_shots=split_shots, top_segs=top_segs, bottom_segs=bottom_segs,
                         panel_w=pw if zoomed else None, top_ys=top_ys, bottom_ys=bottom_ys)
    return Framing("split", graph, faces)


def smart_crop_expr(
    video: Path,
    start: float,
    end: float,
    cuts: list[float],
    target_w: int = 1080,
    target_h: int = 1920,
) -> str | None:
    """Crop `x` expression of the smart layout, or None if there is nothing to track."""
    framing = plan_framing(video, start, end, cuts, layout="smart", width=target_w, height=target_h)
    if framing.layout != "smart" or not framing.filter:
        return None
    marker = ":x='"
    i = framing.filter.find(marker)
    return framing.filter[i + len(marker): framing.filter.rindex("':y=0")] if i >= 0 else None

