import re

from reelcut.captions.ass import ass_time, build_ass, chunk_words, timed_chunks
from reelcut.models import Word


def timed(tokens, start=0.0, word_len=0.3):
    return [Word(t, start + i * word_len, start + (i + 1) * word_len) for i, t in enumerate(tokens)]


def dialogue_lines(ass):
    return [line for line in ass.splitlines() if line.startswith("Dialogue:")]


def event_times(line):
    parts = line.split(",", 9)
    return parts[1], parts[2]


def to_seconds(stamp):
    h, m, s = stamp.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def test_ass_time_format():
    assert ass_time(0) == "0:00:00.00"
    assert ass_time(61.5) == "0:01:01.50"
    assert ass_time(3725.25) == "1:02:05.25"


def test_ass_time_never_rounds_to_sixty_seconds():
    assert ass_time(59.999) == "0:01:00.00"


def test_chunk_max_words():
    chunks = chunk_words(timed(["a", "b", "c", "d", "e", "f", "g"]), max_words=3, max_chars=100)
    assert [[w.text for w in c] for c in chunks] == [["a", "b", "c"], ["d", "e", "f"], ["g"]]


def test_chunk_max_chars():
    chunks = chunk_words(timed(["extraordinary", "circumstances", "ok"]), max_words=3, max_chars=18)
    assert [[w.text for w in c] for c in chunks] == [["extraordinary"], ["circumstances", "ok"]]


def test_chunk_breaks_after_sentence_end():
    chunks = chunk_words(timed(["done.", "next", "one"]), max_chars=100)
    assert [[w.text for w in c] for c in chunks] == [["done."], ["next", "one"]]


def test_chunk_breaks_after_comma():
    chunks = chunk_words(timed(["well,", "then"]), max_chars=100)
    assert [[w.text for w in c] for c in chunks] == [["well,"], ["then"]]


def test_chunk_breaks_on_pause():
    words = [Word("a", 0.0, 0.3), Word("b", 1.0, 1.3)]
    assert [[w.text for w in c] for c in chunk_words(words)] == [["a"], ["b"]]


def test_one_dialogue_line_per_word():
    ass = build_ass(timed(["a", "b", "c", "d", "e"]))
    assert len(dialogue_lines(ass)) == 5


def test_highlighted_word_is_coloured():
    ass = build_ass(timed(["one", "two"]), highlight="FFE500")
    first, second = dialogue_lines(ass)
    assert first.endswith(r"{\c&H00E5FF&}ONE{\c&HFFFFFF&} TWO")
    assert second.endswith(r"ONE {\c&H00E5FF&}TWO{\c&HFFFFFF&}")


def test_text_is_uppercase():
    ass = build_ass(timed(["quiet", "words"]))
    assert "QUIET" in ass and "quiet" not in ass


def test_events_do_not_overlap():
    words = timed(["a", "b", "c", "d"]) + [Word("e", 1.25, 1.6), Word("f", 1.6, 2.0)]
    lines = dialogue_lines(build_ass(words))
    spans = [tuple(map(to_seconds, event_times(line))) for line in lines]
    for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
        assert e1 <= s2
        assert e1 > s1


def test_braces_stripped():
    ass = build_ass(timed(["{evil}", "ok"]))
    for line in dialogue_lines(ass):
        text = line.split(",", 9)[9]
        text = re.sub(r"^\{\\an\d\\pos\(\d+,\d+\)[^}]*\}", "", text)  # leading layout tags
        assert not re.search(r"\{(?!\\c&H[0-9A-F]{6}&\})", text)
        assert "EVIL" in text


def test_script_resolution_matches_frame():
    ass = build_ass(timed(["a"]), width=1080, height=1920)
    assert "PlayResX: 1080" in ass
    assert "PlayResY: 1920" in ass


def test_timed_chunks_end_at_next_chunk_start():
    # "a b c" ends at 0.9 and "d" starts at 0.9: no lingering past the next caption.
    chunks = timed_chunks(timed(["a", "b", "c", "d"]))
    assert [(c["start"], c["end"]) for c in chunks] == [(0.0, 0.9), (0.9, 1.5)]
    assert chunks[0]["words"] == [
        {"text": "A", "start": 0.0, "end": 0.3},
        {"text": "B", "start": 0.3, "end": 0.6},
        {"text": "C", "start": 0.6, "end": 0.9},
    ]


def test_timed_chunks_linger_briefly_before_a_pause():
    words = [Word("a", 0.0, 0.3), Word("b", 5.0, 5.3)]
    chunks = timed_chunks(words)
    assert chunks[0]["end"] == 0.6


def test_no_words_gives_no_dialogue():
    assert dialogue_lines(build_ass([])) == []


def test_trailing_comma_and_period_stripped_but_question_kept():
    chunks = timed_chunks(timed(["Simple.", "Really?", "Well,", "go!"]))
    texts = [w["text"] for c in chunks for w in c["words"]]
    assert texts == ["SIMPLE", "REALLY?", "WELL", "GO!"]


def test_preferred_renderer():
    from reelcut.captions.ass import preferred_renderer

    assert preferred_renderer(None) == "ffmpeg"
    assert preferred_renderer({"highlight_type": "color"}) == "ffmpeg"
    assert preferred_renderer({"highlight_type": "box"}) == "remotion"
    assert preferred_renderer({"highlight_type": "glow"}) == "remotion"
    assert preferred_renderer({"highlight_type": "scale"}) == "remotion"
    assert preferred_renderer({"highlight_type": "underline"}) == "remotion"
    assert preferred_renderer({"lines": [{"text": "line1"}, {"text": "line2"}]}) == "remotion"


def test_build_ass_style_options():
    ass = build_ass(timed(["test"]), style={"italic": True, "shadow": "hard", "outline_color": "FF0000"})
    assert "Style: Cap" in ass
    # Check italic -1
    assert ",-1,-1," in ass or ",-1,0," not in ass
    # Check outline colour contains 0000FF (BGR of FF0000)
    assert "&H000000FF" in ass


def _style_line(ass):
    return next(line for line in ass.splitlines() if line.startswith("Style: Cap,"))


def test_grouping_matches_dashboard_preview():
    from reelcut.captions.ass import caption_grouping

    assert caption_grouping({}) == (3, 10)
    assert caption_grouping({"characters": 18, "words_per_caption": 2}) == (6, 18)


def test_caption_anchor_matches_preview_layout():
    # Bottom-centre default: bottom edge at 70% height, centred.
    ass = build_ass(timed(["a"]), width=1080, height=1920, style={"characters": 50})
    assert r"{\an2\pos(540,1344)" in dialogue_lines(ass)[0]
    # Top-left at pos 30%/10%: block left edge = 30 - 46 -> clamped 0.
    ass = build_ass(timed(["a"]), style={"valign": "top", "align": "left", "pos_x": 30, "pos_y": 10})
    assert r"{\an7\pos(0,192)" in dialogue_lines(ass)[0]


def test_font_size_is_relative_to_short_side():
    from reelcut.captions.ass import ass_size_factor

    portrait = _style_line(build_ass(timed(["a"]), width=1080, height=1920, style={"font": "NoSuchFont"}))
    landscape = _style_line(build_ass(timed(["a"]), width=1920, height=1080, style={"font": "NoSuchFont"}))
    assert ass_size_factor("NoSuchFont") == 1.0
    assert portrait.split(",")[2] == landscape.split(",")[2] == "88"


def test_bundled_font_gets_css_to_ass_size_correction():
    from reelcut.captions.ass import ass_size_factor

    # Montserrat's win ascent+descent exceed its em, so ASS must ask for a bigger size.
    assert ass_size_factor("Montserrat") > 1.05


def test_background_box_uses_box_colour():
    line = _style_line(build_ass(timed(["a"]), style={"bg_box": True, "box_color": "#FF0000"}))
    fields = line.split(",")
    assert fields[5] == "&H000000FF"   # OutlineColour = box colour (BGR)
    assert fields[15] == "3"           # BorderStyle 3 = opaque box


def test_highlight_none_does_not_colour_words():
    ass = build_ass(timed(["one", "two"]), style={"highlight_type": "none"})
    assert r"\c&H" not in "\n".join(dialogue_lines(ass))


def test_uppercase_off_keeps_case():
    ass = build_ass(timed(["Quiet", "words"]), style={"uppercase": False})
    assert "Quiet" in ass
