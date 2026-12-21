import pytest

from reelcut.models import Word
from reelcut.speech.timing import clean_words, words_from_segments, words_in_range


def test_words_in_range_are_shifted_to_clip_time():
    words = [Word("a", 1.0, 1.5), Word("b", 10.0, 10.5), Word("c", 11.0, 11.5), Word("d", 30.0, 30.5)]
    assert words_in_range(words, 9.5, 12.0) == [Word("b", 0.5, 1.0), Word("c", 1.5, 2.0)]


def test_words_in_range_clamps_a_word_crossing_the_edge():
    words = [Word("a", 9.0, 10.2), Word("b", 11.8, 12.6)]
    assert words_in_range(words, 10.0, 12.0) == [Word("a", 0.0, 0.2), Word("b", 1.8, 2.0)]


def seg(start, end, words=None, text=""):
    s = {"start": start, "end": end, "text": text}
    if words is not None:
        s["words"] = words
    return s


def test_passes_through_timed_words():
    segments = [seg(0, 2, [
        {"word": "hello", "start": 0.0, "end": 0.5},
        {"word": "world", "start": 0.6, "end": 1.2},
    ])]
    assert words_from_segments(segments) == [
        Word("hello", 0.0, 0.5),
        Word("world", 0.6, 1.2),
    ]


def test_fills_single_missing_word():
    segments = [seg(0, 3, [
        {"word": "a", "start": 0.0, "end": 1.0},
        {"word": "2014"},
        {"word": "b", "start": 2.0, "end": 3.0},
    ])]
    words = words_from_segments(segments)
    assert words[1] == Word("2014", 1.0, 2.0)


def test_fills_missing_at_segment_edges():
    segments = [seg(10, 14, [
        {"word": "5"},
        {"word": "mid", "start": 11.0, "end": 12.0},
        {"word": "7"},
        {"word": "8"},
    ])]
    words = words_from_segments(segments)
    assert words[0] == Word("5", 10.0, 11.0)
    assert words[2] == Word("7", 12.0, 13.0)
    assert words[3] == Word("8", 13.0, 14.0)


def test_segment_without_words_is_spread_evenly():
    segments = [seg(0, 4, text="one two three four")]
    assert words_from_segments(segments) == [
        Word("one", 0.0, 1.0),
        Word("two", 1.0, 2.0),
        Word("three", 2.0, 3.0),
        Word("four", 3.0, 4.0),
    ]


def test_drops_empty_words():
    segments = [seg(0, 2, [
        {"word": " ", "start": 0.0, "end": 0.1},
        {"word": " ok ", "start": 0.2, "end": 0.9},
    ])]
    assert words_from_segments(segments) == [Word("ok", 0.2, 0.9)]


def test_end_before_start_is_corrected():
    segments = [seg(0, 2, [{"word": "x", "start": 1.0, "end": 0.5}])]
    assert words_from_segments(segments) == [Word("x", 1.0, 1.0)]


def test_words_are_time_ordered_across_segments():
    segments = [
        seg(5, 6, [{"word": "late", "start": 5.0, "end": 5.5}]),
        seg(0, 1, [{"word": "early", "start": 0.0, "end": 0.5}]),
    ]
    assert [w.text for w in words_from_segments(segments)] == ["early", "late"]


def test_clean_words_drops_whisper_repetition_hallucinations():
    words = [Word("Hello", 0.0, 0.4)] + [
        Word("Hey,", 1.0 + i * 0.2, 1.15 + i * 0.2) for i in range(12)
    ] + [Word("Welcome.", 5.0, 5.5)]
    assert [w.text for w in clean_words(words)] == ["Hello", "Welcome."]


def test_clean_words_keeps_natural_triple_repeat():
    words = [Word("no,", 0.0, 0.2), Word("no,", 0.2, 0.4), Word("no!", 0.4, 0.6)]
    assert len(clean_words(words)) == 3


def test_clean_words_drops_two_word_repetition_loop():
    loop = []
    t = 0.0
    for _ in range(5):
        loop.append(Word("thank", t, t + 0.2))
        loop.append(Word("you.", t + 0.2, t + 0.4))
        t += 0.5
    words = [Word("Okay.", 0.0, 0.2)] + loop + [Word("Done.", 5.0, 5.4)]
    assert [w.text for w in clean_words(words)] == ["Okay.", "Done."]


def test_clean_words_clamps_abnormally_long_word():
    # Stretched forward into trailing silence -> clamps end.
    trailing = clean_words([Word("everything.", 10.0, 14.0), Word("Next", 17.0, 17.4)])
    assert trailing[0] == Word("everything.", 10.0, 11.5)

    # Stretched backward into leading silence before next word -> clamps start,
    # keeping "What's" attached to "up?".
    leading = clean_words([Word("What's", 10.0, 13.5), Word("up?", 13.6, 13.9)])
    assert leading[0] == Word("What's", 12.0, 13.5)
    assert leading[1].start - leading[0].end == pytest.approx(0.1)
