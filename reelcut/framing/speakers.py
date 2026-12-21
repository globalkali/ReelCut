"""Who is on screen and who is talking: pure logic, no video decoding.

`faces.py` produces `FrameSample`s (face boxes plus a mouth-movement score per
face). This module links those faces into per-shot tracks, matches diarized
speakers to tracks by mouth movement, and builds an "active speaker" timeline
with a minimum hold so the crop never ping-pongs.

All times are seconds from the clip start; all boxes are normalized to [0, 1]
of the source frame (x, y = top-left corner).
"""

from dataclasses import dataclass, field
from statistics import mean, median

from reelcut.models import Word

MIN_FACE_SCORE = 0.55
MIN_FACE_WIDTH = 0.025
MAX_GAP_SECONDS = 1.6        # a track survives this long without a detection
MIN_HOLD_SECONDS = 1.5       # never switch speakers faster than this
TURN_GAP_SECONDS = 0.6       # silence that splits one speaker's words into two turns
WINDOW_SECONDS = 1.0         # without diarization, pick the talker per window this long
PROMINENT_SIZE = 0.45        # faces smaller than this share of the biggest are background


@dataclass(frozen=True)
class FaceObs:
    t: float
    x: float
    y: float
    w: float
    h: float
    score: float
    mouth: float = 0.0

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0


@dataclass
class FrameSample:
    t: float
    faces: list[FaceObs]
    saliency_x: float = 0.5
    edges: object = None   # per-column vertical-edge strength (numpy array), for seam detection


@dataclass
class Track:
    obs: list[FaceObs] = field(default_factory=list)

    @property
    def cx(self) -> float:
        return median(o.cx for o in self.obs)

    @property
    def size(self) -> float:
        return median(o.w for o in self.obs)

    @property
    def left(self) -> float:
        return median(o.x for o in self.obs)

    @property
    def right(self) -> float:
        return median(o.x + o.w for o in self.obs)

    def mouth_between(self, a: float, b: float) -> list[float]:
        return [o.mouth for o in self.obs if a <= o.t < b]


def _usable(face: FaceObs) -> bool:
    return face.score >= MIN_FACE_SCORE and face.w >= MIN_FACE_WIDTH


def link_tracks(samples: list[FrameSample], t0: float, t1: float) -> list[Track]:
    """Link face detections inside `[t0, t1)` (one shot) into tracks of the same face.

    A face joins the nearest live track whose last box is close (by centre
    distance relative to face width) and of similar size. Tracks seen in fewer
    than a quarter of the shot's samples are dropped as detector noise.
    """
    shot = sorted((s for s in samples if t0 <= s.t < t1), key=lambda s: s.t)
    tracks: list[Track] = []
    for sample in shot:
        faces = sorted((f for f in sample.faces if _usable(f)), key=lambda f: f.w, reverse=True)
        taken: set[int] = set()
        for face in faces:
            best, best_d = None, None
            for i, tr in enumerate(tracks):
                if i in taken:
                    continue
                last = tr.obs[-1]
                if sample.t - last.t > MAX_GAP_SECONDS:
                    continue
                ratio = face.w / max(1e-6, last.w)
                if not 0.6 <= ratio <= 1.6:
                    continue
                d = ((face.cx - last.cx) ** 2 + (face.cy - last.cy) ** 2) ** 0.5
                if d > max(0.6 * last.w, 0.05):
                    continue
                if best_d is None or d < best_d:
                    best, best_d = i, d
            if best is None:
                tracks.append(Track([face]))
                taken.add(len(tracks) - 1)
            else:
                tracks[best].obs.append(face)
                taken.add(best)
    need = max(1, round(0.25 * len(shot)))
    return [t for t in tracks if len(t.obs) >= need]


def seen_together(a: Track, b: Track) -> float:
    """Share of the shorter track's detections made in the same frame as the other's.

    Two people in one shot are on screen at the same time; pieces of one face
    that the linker broke apart (a fast move) never are.
    """
    ta, tb = {o.t for o in a.obs}, {o.t for o in b.obs}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / min(len(ta), len(tb))


def prominent_tracks(tracks: list[Track]) -> list[Track]:
    """Drop small background faces; keep tracks at least PROMINENT_SIZE of the biggest."""
    if not tracks:
        return []
    biggest = max(t.size for t in tracks)
    keep = [t for t in tracks if t.size >= PROMINENT_SIZE * biggest]
    return sorted(keep, key=lambda t: t.size * len(t.obs), reverse=True)


def speech_turns(
    words: list[Word], offset: float, t0: float, t1: float, gap: float = TURN_GAP_SECONDS
) -> list[tuple[float, float, int | None]]:
    """Group words (absolute times) into `(start, end, speaker)` turns, clip-relative,
    clipped to `[t0, t1]`. A change of speaker or a pause longer than `gap` starts a turn."""
    turns: list[list] = []
    for w in sorted(words, key=lambda w: w.start):
        a, b = w.start - offset, w.end - offset
        if b <= t0 or a >= t1:
            continue
        a, b = max(a, t0), min(b, t1)
        if turns and turns[-1][2] == w.speaker and a - turns[-1][1] <= gap:
            turns[-1][1] = max(turns[-1][1], b)
        else:
            turns.append([a, b, w.speaker])
    return [(round(a, 3), round(b, 3), s) for a, b, s in turns]


def map_speakers(tracks: list[Track], turns: list[tuple[float, float, int | None]]) -> dict[int, int]:
    """Match each diarized speaker to the track whose mouth moves during their turns.

    Score = mean mouth movement during that speaker's turns minus the track's
    mean during everyone else's turns. Pairs are assigned greedily, best first,
    one track per speaker, and only when the score is positive.
    """
    speakers = sorted({s for _, _, s in turns if s is not None})
    if not speakers or not tracks:
        return {}
    scores: list[tuple[float, int, int]] = []
    for s in speakers:
        for j, tr in enumerate(tracks):
            own = [m for a, b, sp in turns if sp == s for m in tr.mouth_between(a, b)]
            other = [m for a, b, sp in turns if sp != s for m in tr.mouth_between(a, b)]
            if len(own) < 2:
                continue
            baseline = mean(other) if other else mean(o.mouth for o in tr.obs)
            if not other and len(tracks) > 1:
                # Only one speaker talks in this shot: compare against the other faces.
                rivals = [m for k, t2 in enumerate(tracks) if k != j
                          for a, b, sp in turns if sp == s for m in t2.mouth_between(a, b)]
                baseline = mean(rivals) if rivals else baseline
            scores.append((mean(own) - baseline, s, j))
    mapping: dict[int, int] = {}
    used: set[int] = set()
    for score, s, j in sorted(scores, reverse=True):
        if score <= 0 or s in mapping or j in used:
            continue
        mapping[s] = j
        used.add(j)
    return mapping


def _loudest_mouth(tracks: list[Track], a: float, b: float) -> int | None:
    best, best_m = None, 0.0
    for j, tr in enumerate(tracks):
        ms = tr.mouth_between(a, b)
        if ms and mean(ms) > best_m:
            best, best_m = j, mean(ms)
    return best


def active_segments(
    tracks: list[Track],
    turns: list[tuple[float, float, int | None]],
    mapping: dict[int, int],
    t0: float,
    t1: float,
    min_hold: float = MIN_HOLD_SECONDS,
) -> list[tuple[float, float, int]]:
    """Who to frame over `[t0, t1]`: `(start, end, track_index)` segments covering it.

    Each turn frames its mapped speaker; an unmapped turn (or a transcript with
    no speakers) frames whoever's mouth moves most, per WINDOW_SECONDS. Gaps
    keep the previous person. Segments shorter than `min_hold` are absorbed
    into a neighbour, so switches are rare, hard and on turn boundaries.
    """
    if not tracks:
        return []
    default = 0  # tracks are passed most-prominent first
    picks: list[tuple[float, float, int]] = []
    for a, b, s in turns:
        if s is not None and s in mapping:
            picks.append((a, b, mapping[s]))
            continue
        t = a
        while t < b - 1e-6:
            e = min(b, t + WINDOW_SECONDS)
            j = _loudest_mouth(tracks, t, e)
            if j is not None:
                picks.append((t, e, j))
            t = e
    if not picks:
        return [(t0, t1, default)]

    # Cover [t0, t1]: each pick runs until the next pick starts.
    segs: list[list] = []
    for i, (a, _, j) in enumerate(picks):
        start = t0 if i == 0 else a
        end = picks[i + 1][0] if i + 1 < len(picks) else t1
        if end - start <= 1e-6:
            continue
        if segs and segs[-1][2] == j:
            segs[-1][1] = end
        else:
            segs.append([start, end, j])

    # Absorb segments shorter than the hold, shortest first, into the longer neighbour.
    changed = True
    while changed and len(segs) > 1:
        changed = False
        short = [i for i, s in enumerate(segs) if s[1] - s[0] < min_hold]
        if not short:
            break
        i = min(short, key=lambda k: segs[k][1] - segs[k][0])
        if i == 0:
            n = 1
        elif i == len(segs) - 1:
            n = i - 1
        else:
            prev_len = segs[i - 1][1] - segs[i - 1][0]
            next_len = segs[i + 1][1] - segs[i + 1][0]
            n = i - 1 if prev_len >= next_len else i + 1
        lo, hi = min(i, n), max(i, n)
        segs[lo] = [segs[lo][0], segs[hi][1], segs[n][2]]
        del segs[hi]
        # Re-merge equal neighbours created by the absorb.
        merged: list[list] = []
        for s in segs:
            if merged and merged[-1][2] == s[2]:
                merged[-1][1] = s[1]
            else:
                merged.append(s)
        segs = merged
        changed = True
    return [(round(a, 3), round(b, 3), j) for a, b, j in segs]


def speaker_shares(turns: list[tuple[float, float, int | None]]) -> dict[int, float]:
    """Share of speaking time per diarized speaker (speakers only, None ignored)."""
    total: dict[int, float] = {}
    for a, b, s in turns:
        if s is not None:
            total[s] = total.get(s, 0.0) + (b - a)
    whole = sum(total.values())
    return {s: v / whole for s, v in total.items()} if whole > 0 else {}
