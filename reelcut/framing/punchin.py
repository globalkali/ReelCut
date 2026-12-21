"""Punch-in zooms: a quick zoom on emphasis moments, held to the end of the sentence.

Emphasis = a sentence where the audio gets louder than the speaker's usual
level (an `EnergyProfile` peak). The zoom is an instant "jump zoom", the
common short-form edit, drawn by overlaying a zoomed copy of the frame during
each punch range; no per-frame scaling, so it never jitters.
"""

from reelcut.models import Word
from reelcut.selection.picker import build_sentences

ZOOM = {"subtle": 1.08, "strong": 1.15}
MIN_PUNCH = 1.0        # seconds; shorter emphasis isn't worth a zoom
MAX_PUNCH = 4.0        # never hold a zoom longer than this
MIN_GAP = 6.0          # seconds between punch-ins, so it stays an accent
NOT_BEFORE = 1.0       # leave the opening second alone
ZOOM_Y_BIAS = 0.35     # zoom toward the upper part of the frame, where faces are


def punch_in_ranges(
    words: list[Word],
    peak_seconds: list[int],
    start: float,
    end: float,
) -> list[tuple[float, float]]:
    """Clip-relative `(from, to)` zoom ranges for the sentences of `[start, end]` that
    contain a loudness peak. Words and peaks are in source-video seconds."""
    peaks = sorted(peak_seconds)
    inside = [w for w in words if w.start >= start - 1e-3 and w.end <= end + 1e-3]
    out: list[tuple[float, float]] = []
    last_end = -1e9
    for sentence in build_sentences(inside):
        hit = next((p for p in peaks if sentence.start - 0.5 <= p < sentence.end), None)
        if hit is None:
            continue
        first = next((w for w in sentence.words if w.end > hit), sentence.words[0])
        a = max(sentence.start, first.start - 0.05) - start
        b = min(end, sentence.end + 0.15) - start
        if a < NOT_BEFORE or a - last_end < MIN_GAP:
            continue
        b = min(b, a + MAX_PUNCH)
        if b - a < MIN_PUNCH:
            continue
        out.append((round(a, 3), round(b, 3)))
        last_end = b
    return out


def add_punch_ins(graph: str, width: int, height: int, ranges: list[tuple[float, float]], strength: str) -> str:
    """Append punch-in zooms to a filter graph that ends in `[v]`."""
    zoom = ZOOM.get(strength)
    if not zoom or not ranges or not graph.endswith("[v]"):
        return graph
    base = graph[: -len("[v]")] + "[pre]"
    enable = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in ranges)
    return (
        f"{base};[pre]split[pa][pb];"
        f"[pb]crop=w='iw/{zoom}':h='ih/{zoom}':x='(iw-ow)/2':y='(ih-oh)*{ZOOM_Y_BIAS}',"
        f"scale={width}:{height},setsar=1[pz];"
        f"[pa][pz]overlay=0:0:enable='{enable}',setsar=1[v]"
    )
