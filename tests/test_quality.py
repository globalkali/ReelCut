from clipper.models import Word
from clipper.quality import (
    caption_rect,
    evaluate,
    face_overlap_share,
    parse_media_log,
    safe_zone_problem,
    suggest_caption_position,
)

W, H = 1080, 1920
WORDS = [Word("hello", 0.4, 0.8), Word("there", 0.9, 1.3), Word("friend", 1.4, 2.0)]
GOOD_MEDIA = {"black": [], "freeze": [], "lufs": -14.2, "peak": -1.8}

LOG = """
[blackdetect @ 0x1] black_start:0 black_end:0.4 black_duration:0.4
[freezedetect @ 0x2] lavfi.freezedetect.freeze_start: 18.5
[Parsed_ebur128_0 @ 0x3] Summary:
  Integrated loudness:
    I:         -13.6 LUFS
  True peak:
    Peak:       -1.2 dBFS
"""


def _faces_at(y, h=0.12, n=10):
    return [(i * 0.5, 0.4, y, 0.2, h) for i in range(n)]


def by_id(report):
    return {c["id"]: c for c in report["checks"]}


def test_parse_media_log():
    m = parse_media_log(LOG)
    assert m["black"] == [(0.0, 0.4)]
    assert m["freeze"] == [(18.5, None)]
    assert m["lufs"] == -13.6 and m["peak"] == -1.2


def test_caption_rect_bottom_anchor_ends_at_pos_y():
    x0, y0, x1, y1 = caption_rect({}, W, H)
    assert y1 == 0.7 and 0.6 < y0 < 0.7
    assert abs((x0 + x1) / 2 - 0.5) < 1e-3
    top = caption_rect({"valign": "top"}, W, H)
    assert top[1] == 0.18


def test_clean_clip_passes_everything():
    report = evaluate(GOOD_MEDIA, 2.5, WORDS, _faces_at(0.2), {}, W, H)
    assert report["passed"] == report["total"] == 7


def test_black_start_and_frozen_end_flagged():
    media = {**GOOD_MEDIA, "black": [(0.0, 0.4)], "freeze": [(1.2, None)]}
    c = by_id(evaluate(media, 2.5, WORDS, [], {}, W, H))["picture"]
    assert not c["ok"] and "start" in c["message"] and c["at"] == 0.0


def test_clipped_first_word_flagged():
    words = [Word("hello", 0.0, 0.4)] + WORDS[1:]
    c = by_id(evaluate(GOOD_MEDIA, 2.5, words, [], {}, W, H))["edges"]
    assert not c["ok"] and "hello" in c["message"]


def test_caption_over_face_suggests_moving_captions():
    faces = _faces_at(0.6)  # face right where bottom captions sit
    assert face_overlap_share(faces, caption_rect({}, W, H)) == 1.0
    c = by_id(evaluate(GOOD_MEDIA, 2.5, WORDS, faces, {}, W, H))["caption_face"]
    assert not c["ok"]
    assert c["fix"]["style"]["valign"] in ("middle", "top")


def test_split_screen_faces_move_captions_to_the_middle_seam():
    faces = [(t, 0.4, 0.15, 0.2, 0.15) for t in range(5)] + [(t, 0.4, 0.62, 0.2, 0.15) for t in range(5)]
    assert suggest_caption_position(faces, {}, W, H, "9:16") == {"valign": "middle", "pos_y": 50.0}


def test_no_suggestion_when_already_fine():
    assert suggest_caption_position(_faces_at(0.2), {}, W, H, "9:16") is None


def test_face_cut_by_edge_flagged():
    faces = [(i * 0.5, -0.1, 0.2, 0.25, 0.2) for i in range(6)]
    c = by_id(evaluate(GOOD_MEDIA, 2.5, WORDS, faces, {}, W, H))["face_cut"]
    assert not c["ok"]


def test_loudness_off_target_flagged():
    c = by_id(evaluate({**GOOD_MEDIA, "lufs": -20.0}, 2.5, WORDS, [], {}, W, H))["loudness"]
    assert not c["ok"] and "-20.0" in c["message"]


def test_safe_zone_only_for_vertical():
    low = caption_rect({"pos_y": 90}, W, H)
    assert safe_zone_problem(low, "9:16")
    assert safe_zone_problem(low, "16:9") is None
    assert "safe_zone" not in by_id(evaluate(GOOD_MEDIA, 2.5, WORDS, [], {}, 1920, 1080, "16:9"))


def test_words_outside_clip_flagged():
    words = WORDS + [Word("late", 5.0, 5.4)]
    c = by_id(evaluate(GOOD_MEDIA, 2.5, words, [], {}, W, H))["timing"]
    assert not c["ok"]
