from reelcut.media.ffmpeg import layout_filter
from reelcut.models import Word
from reelcut.framing.punchin import add_punch_ins, punch_in_ranges


def _sentences(start, n, length=3.0):
    """n sentences of three words, each `length` seconds, 0.3 s apart."""
    words = []
    for k in range(n):
        s = start + k * (length + 0.3)
        words += [Word("one", s, s + 0.8), Word("two", s + 1.0, s + 1.8), Word("three.", s + 2.0, s + length)]
    return words


def test_punch_in_covers_the_loud_sentence_until_its_end():
    words = _sentences(100.0, 6)                # sentence 2 runs 106.6-109.6
    ranges = punch_in_ranges(words, [107], 100.0, 120.0)
    # Second 107 falls inside "one" (106.6-107.4): zoom from that word to sentence end + 0.15.
    assert ranges == [(6.6, 9.75)]


def test_punch_ins_are_spaced_and_skip_the_opening():
    words = _sentences(0.0, 10)
    peaks = [0, 4, 7, 11, 14, 24]
    ranges = punch_in_ranges(words, peaks, 0.0, 33.0)
    starts = [a for a, _ in ranges]
    assert starts and starts[0] >= 1.0
    assert all(b - a >= 6.0 for a, b in zip(starts, starts[1:]))
    assert all(1.0 <= b - a <= 4.0 for a, b in ranges)


def test_no_peaks_no_punch_ins():
    assert punch_in_ranges(_sentences(0.0, 5), [], 0.0, 20.0) == []


def test_add_punch_ins_overlays_a_zoomed_copy():
    g = add_punch_ins(layout_filter("crop"), 1080, 1920, [(2.0, 4.0)], "subtle")
    assert g.endswith("[v]") and g.count("[v]") == 1
    assert "crop=w='iw/1.08'" in g
    assert "overlay=0:0:enable='between(t,2.000,4.000)'" in g


def test_add_punch_ins_off_leaves_graph_alone():
    base = layout_filter("crop")
    assert add_punch_ins(base, 1080, 1920, [(2.0, 4.0)], "off") == base
    assert add_punch_ins(base, 1080, 1920, [], "strong") == base
