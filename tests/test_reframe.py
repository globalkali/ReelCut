import shutil
import subprocess

import pytest

from reelcut.framing.reframe import (
    crop_x_expression,
    pick_face_x,
    shot_ranges,
    smart_crop_expr,
    smooth_shot_positions,
)


def test_shot_ranges_splits_on_internal_cuts():
    assert shot_ranges(10.0, [3.0, 7.5]) == [(0.0, 3.0), (3.0, 7.5), (7.5, 10.0)]


def test_shot_ranges_ignores_edge_slivers():
    assert shot_ranges(10.0, [0.1, 5.0, 9.9]) == [(0.0, 5.0), (5.0, 10.0)]


def test_pick_face_x_tracks_off_center_face():
    # Character on right third (x=0.78..0.88) in 16:9->9:16 (crop_frac=0.316)
    cx = pick_face_x([(0.78, 0.2, 0.10, 0.20, 0.90)], crop_frac=0.316)
    assert cx == pytest.approx(0.83)


def test_pick_face_x_clamps_near_edge_to_keep_crop_inside_frame():
    cx = pick_face_x([(0.92, 0.2, 0.06, 0.12, 0.92)], crop_frac=0.316)
    assert cx == pytest.approx(1.0 - 0.316 / 2.0)


def test_pick_face_x_frames_two_close_faces_together():
    faces = [
        (0.20, 0.2, 0.08, 0.15, 0.90),
        (0.32, 0.2, 0.08, 0.15, 0.85),
    ]
    cx = pick_face_x(faces, crop_frac=0.316)
    assert cx == pytest.approx(0.30)


def test_pick_face_x_focuses_primary_face_when_two_faces_are_far_apart():
    # Two speakers at opposite edges: centering at 0.5 would cut both in half.
    faces = [
        (0.05, 0.2, 0.08, 0.15, 0.80),
        (0.80, 0.2, 0.12, 0.22, 0.92),  # larger, more prominent
    ]
    cx = pick_face_x(faces, crop_frac=0.316)
    assert cx > 0.75


def test_pick_face_x_ignores_low_confidence_or_tiny_faces():
    assert pick_face_x([(0.2, 0.2, 0.1, 0.1, 0.30)], crop_frac=0.316) is None
    assert pick_face_x([(0.2, 0.2, 0.01, 0.02, 0.95)], crop_frac=0.316) is None


def test_smooth_short_shot_stays_steady_on_median():
    segs = smooth_shot_positions([(0.5, 0.2), (1.2, 0.8), (2.0, 0.22)], 0.0, 2.5)
    assert len(segs) == 1
    assert segs[0] == (0.0, 2.5, 0.22, 0.22)


def test_smooth_long_shot_pans_when_subject_moves():
    samples = [(0.5, 0.2), (1.5, 0.22), (2.5, 0.5), (3.5, 0.75), (4.5, 0.78)]
    segs = smooth_shot_positions(samples, 0.0, 5.0)
    assert len(segs) > 1
    assert segs[0][0] == 0.0
    assert segs[-1][1] == 5.0
    assert segs[-1][3] > segs[0][2]


def test_crop_x_expression_single_and_multi_shot():
    single = crop_x_expression([(0.0, 3.0, 0.75, 0.75)])
    assert "iw*0.7500-ow/2" in single
    assert "if(" not in single

    multi = crop_x_expression([(0.0, 2.0, 0.25, 0.25), (2.0, 5.0, 0.75, 0.75)])
    assert multi.startswith("if(lt(t,2.000),")
    assert "iw*0.2500-ow/2" in multi
    assert "iw*0.7500-ow/2" in multi


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_smart_crop_expr_skips_already_vertical_video(tmp_path):
    pytest.importorskip("cv2")
    video = tmp_path / "vertical.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", "color=black:s=720x1280:r=15:d=2",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    assert smart_crop_expr(video, 0.0, 2.0, cuts=[]) is None


# --- speaker-aware framing -------------------------------------------------

from reelcut.media.ffmpeg import split_filter, split_heights  # noqa: E402
from reelcut.framing.reframe import ShotPlan, choose_layout, output_faces, plan_shots, single_segments  # noqa: E402
from reelcut.media.silence import remap_times_through_cuts  # noqa: E402
from reelcut.framing.speakers import FaceObs, FrameSample  # noqa: E402

CROP_916 = (1080 / 1920) / (16 / 9)  # 0.316 of a 16:9 source


def _two_shot_samples(talker, end=10.0):
    out, t = [], 0.0
    while t < end:
        who = talker(t)
        out.append(FrameSample(t, [
            FaceObs(t, 0.15, 0.3, 0.1, 0.18, 0.9, 6.0 if who == "L" else 0.4),
            FaceObs(t, 0.72, 0.3, 0.1, 0.18, 0.9, 6.0 if who == "R" else 0.4),
        ]))
        t = round(t + 0.4, 3)
    return out


def test_split_filter_stacks_two_even_panels():
    g = split_filter(1080, 1920, "0", "0")
    assert "vstack=inputs=2" in g and g.endswith("[v]")
    assert "scale=1080:960" in g and "overlay" not in g
    assert split_heights(1350) == (674, 676)


def test_split_filter_overlays_single_crop_during_single_shots():
    g = split_filter(1080, 1920, "0", "0", single_x="(iw-ow)/2", single_ranges=[(2.0, 4.5)])
    assert "split=3" in g
    assert "overlay=0:0:enable='between(t,2.000,4.500)'" in g


def test_two_shot_follows_the_talking_face_with_hard_switch():
    samples = _two_shot_samples(lambda t: "L" if t < 5 else "R")
    turns = [(0.0, 4.9, 0), (5.0, 10.0, 1)]
    plans = plan_shots(samples, 10.0, [], turns, CROP_916)
    assert len(plans) == 1 and plans[0].two_shot
    segs = single_segments(plans[0], samples, turns, CROP_916)
    assert segs[0][2] < 0.4 and segs[-1][3] > 0.6      # left person first, then right
    switch = [s for s in segs if s[0] == 5.0]
    assert switch and switch[0][2] == switch[0][3]      # a cut, not a pan


def test_close_faces_still_framed_together():
    samples = [FrameSample(t / 2, [FaceObs(t / 2, 0.40, 0.3, 0.05, 0.1, 0.9),
                                   FaceObs(t / 2, 0.52, 0.3, 0.05, 0.1, 0.9)]) for t in range(10)]
    plans = plan_shots(samples, 5.0, [], [], CROP_916)
    assert not plans[0].two_shot


def _plan(two):
    return ShotPlan(0.0, 10.0, [], {}, two)


def test_auto_picks_split_only_for_rapid_back_and_forth():
    rapid = [(i * 2.0, i * 2.0 + 1.8, i % 2) for i in range(5)]
    slow = [(0.0, 5.0, 0), (5.0, 10.0, 1)]
    assert choose_layout([_plan(True)], rapid, 10.0, split_possible=True) == "split"
    assert choose_layout([_plan(True)], slow, 10.0, split_possible=True) == "smart"
    assert choose_layout([_plan(False)], rapid, 10.0, split_possible=True) == "smart"
    assert choose_layout([_plan(True)], rapid, 10.0, split_possible=False) == "smart"
    no_speakers = [(0.0, 10.0, None)]
    assert choose_layout([_plan(True)], no_speakers, 10.0, split_possible=True) == "smart"


def test_output_faces_maps_face_into_the_crop_window():
    s = [FrameSample(1.0, [FaceObs(1.0, 0.45, 0.3, 0.1, 0.2, 0.9)])]
    single = [(0.0, 10.0, 0.5, 0.5)]
    (t, x, y, w, h), = output_faces(s, "smart", 16 / 9, 1080, 1920, single=single)
    assert t == 1.0 and abs(w - 0.1 / CROP_916) < 1e-3 and y == 0.3
    assert abs((x + w / 2) - 0.5) < 1e-3                 # face centred in the output
    off = [FrameSample(1.0, [FaceObs(1.0, 0.9, 0.3, 0.05, 0.1, 0.9)])]
    assert output_faces(off, "smart", 16 / 9, 1080, 1920, single=single) == []


def test_output_faces_blur_layout_letterboxes_vertically():
    s = [FrameSample(0.0, [FaceObs(0.0, 0.5, 0.0, 0.1, 1.0, 0.9)])]
    (_, x, y, w, h), = output_faces(s, "blur", 16 / 9, 1080, 1920)
    assert x == 0.5 and abs(h - (1080 / 1920) / (16 / 9)) < 1e-3 and abs(y - (1 - h) / 2) < 1e-3


def test_remap_times_through_cuts_moves_and_drops():
    slices = [(0.0, 2.0, 0.0, 2.0), (2.0, 5.0, 3.0, 6.0)]
    items = [(1.0, "a"), (2.5, "gone"), (4.0, "b")]
    assert remap_times_through_cuts(items, slices) == [(1.0, "a"), (3.0, "b")]


def test_one_moving_face_split_into_fragments_is_not_a_two_shot():
    # One person sweeps across the frame faster than the tracker links: the
    # pieces are never on screen together, so this is not two people.
    xs = [0.55, 0.53, 0.50, 0.40, 0.33, 0.31, 0.33, 0.42, 0.52, 0.66, 0.60, 0.56, 0.55, 0.55, 0.56]
    samples = [FrameSample(i * 0.4, [FaceObs(i * 0.4, x, 0.3, 0.14, 0.25, 0.93)]) for i, x in enumerate(xs)]
    plans = plan_shots(samples, 6.0, [], [], CROP_916)
    assert not plans[0].two_shot


def test_two_shot_pairs_faces_that_share_the_screen():
    # Left person's track breaks in two (a big jump at 4 s); the right person is steady.
    samples = []
    for i in range(25):
        t = round(i * 0.4, 3)
        lx = 0.10 if t < 4 else 0.25
        samples.append(FrameSample(t, [FaceObs(t, lx, 0.3, 0.1, 0.18, 0.9),
                                       FaceObs(t, 0.72, 0.3, 0.1, 0.18, 0.9)]))
    plan = plan_shots(samples, 10.0, [], [], CROP_916)[0]
    assert plan.two_shot
    assert len(plan.tracks) == 2 and plan.tracks[0].cx != plan.tracks[1].cx
    assert any(abs(t.cx - 0.77) < 0.01 for t in plan.tracks)   # the steady right person is in the pair


from reelcut.framing.reframe import find_seam, panel_regions  # noqa: E402

import numpy as np  # noqa: E402


def _edge_sample(t, seam_col=None, width=639):
    prof = np.ones(width, dtype=np.float32)
    if seam_col is not None:
        prof[seam_col] = 8.0
    return FrameSample(t, [], 0.5, edges=prof)


def test_find_seam_spots_a_fixed_vertical_join():
    samples = [_edge_sample(i * 0.4, 319) for i in range(10)]
    assert abs(find_seam(samples) - 0.5) < 0.01


def test_find_seam_ignores_plain_footage_and_wandering_edges():
    assert find_seam([_edge_sample(i * 0.4) for i in range(10)]) is None
    wandering = [_edge_sample(i * 0.4, 200 + 25 * i) for i in range(10)]
    assert find_seam(wandering) is None
    assert find_seam([FrameSample(0.0, [])]) is None        # no edge data at all


def test_panel_regions_keep_each_person_on_their_side_of_the_seam():
    panel_frac = (1080 / 960) / (16 / 9)                    # 0.633: wider than half the source
    pw, regions = panel_regions(panel_frac, [0.5])
    assert abs(pw - 0.5) < 1e-6
    assert regions(0.5) == ((0.0, 0.5), (0.5, 1.0))
    assert regions(None) == ((0.0, 1.0), (0.0, 1.0))
    pw2, _ = panel_regions(panel_frac, [])
    assert pw2 == panel_frac


def test_split_filter_zooms_panels_narrower_than_full_height():
    g = split_filter(1080, 1920, "0", "0", panel_w=0.5, top_y="ih*0.1", bottom_y="0")
    assert "crop=w='iw*0.50000':h='ow*0.88889':x='0':y='ih*0.1'" in g
    assert "scale=1080:960" in g


def test_find_seam_only_looks_between_the_two_faces():
    # A strong fixed edge at 0.3 (a laptop) and the real join at 0.5.
    def sample(t):
        prof = np.ones(639, dtype=np.float32)
        prof[191] = 12.0
        prof[319] = 7.0
        return FrameSample(t, [], 0.5, edges=prof)
    samples = [sample(i * 0.4) for i in range(10)]
    assert abs(find_seam(samples) - 0.3) < 0.01             # unconstrained: the laptop wins
    assert abs(find_seam(samples, (0.36, 0.68)) - 0.5) < 0.01


def test_two_shot_seam_is_never_inside_a_face():
    # Left face spans 0.15-0.35, right face 0.68-0.80; a strong edge at 0.3 must be ignored.
    samples = []
    for i in range(25):
        t = round(i * 0.4, 3)
        prof = np.ones(639, dtype=np.float32)
        prof[191] = 12.0
        prof[319] = 7.0
        samples.append(FrameSample(t, [FaceObs(t, 0.15, 0.3, 0.2, 0.3, 0.9),
                                       FaceObs(t, 0.68, 0.3, 0.12, 0.2, 0.9)], 0.5, edges=prof))
    plan = plan_shots(samples, 10.0, [], [], CROP_916)[0]
    assert plan.two_shot and abs(plan.seam - 0.5) < 0.01
