"""Scene cuts (PySceneDetect) and snapping clip edges to them."""

from pathlib import Path


def snap_to_cuts(
    first_word_start: float,
    last_word_end: float,
    cuts: list[float],
    lead: float = 0.3,
    tail: float = 0.4,
    video_end: float | None = None,
    prev_word_end: float | None = None,
    next_word_start: float | None = None,
    max_snap: float = 1.2,
) -> tuple[float, float]:
    """Pad a clip slightly around its words, aligned cleanly to nearby scene cuts.

    Without this, a clip can open with a few frames of the previous shot, close
    on a flash of the next one, or miss an adjacent scene transition by half a second.
    """
    start = max(0.0, first_word_start - lead)
    if prev_word_end is not None and prev_word_end < first_word_start:
        start = max(start, prev_word_end)

    end = last_word_end + tail
    if video_end is not None:
        end = min(end, video_end)
    if next_word_start is not None and next_word_start > last_word_end:
        end = min(end, next_word_start)

    before_inner = [c for c in cuts if start < c <= first_word_start]
    if before_inner:
        start = max(before_inner)
    elif prev_word_end is not None:
        floor = max(0.0, prev_word_end + 0.05, first_word_start - max_snap)
        before_outer = [c for c in cuts if floor <= c <= start]
        if before_outer:
            start = max(before_outer)

    after_inner = [c for c in cuts if last_word_end <= c < end]
    if after_inner:
        end = min(after_inner)
    elif next_word_start is not None:
        ceil = min(
            video_end if video_end is not None else float("inf"),
            next_word_start - 0.05,
            last_word_end + max_snap,
        )
        after_outer = [c for c in cuts if end <= c <= ceil]
        if after_outer:
            end = min(after_outer)

    return start, end


def detect_cuts(video: Path, start: float, end: float) -> list[float]:
    """Scene cut times (seconds) between `start` and `end`. Empty on any failure."""
    try:
        from scenedetect import AdaptiveDetector, detect

        scenes = detect(
            str(video),
            AdaptiveDetector(),
            # floats mean seconds to PySceneDetect; ints would mean frame numbers
            start_time=max(0.0, float(start)),
            end_time=float(end),
        )
        # Each scene after the first begins at a cut.
        return [scene_start.seconds for scene_start, _ in scenes[1:]]
    except Exception:
        return []
