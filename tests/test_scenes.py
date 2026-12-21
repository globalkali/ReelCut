import shutil
import subprocess

import pytest

from reelcut.media.scenes import detect_cuts, snap_to_cuts


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_detect_cuts_takes_whole_second_ints_as_seconds(tmp_path):
    pytest.importorskip("scenedetect")
    video = tmp_path / "two shots.mp4"
    # 3 s of red then 3 s of blue: one cut at 3.0 s.
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error",
         "-f", "lavfi", "-i", "color=red:s=320x240:r=30:d=3",
         "-f", "lavfi", "-i", "color=blue:s=320x240:r=30:d=3",
         "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]",
         "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    cuts = detect_cuts(video, 0, 6)  # ints, as a caller might pass
    assert cuts == [pytest.approx(3.0, abs=0.1)]


def test_snap_default_padding():
    start, end = snap_to_cuts(10.0, 30.0, cuts=[])
    assert start == pytest.approx(9.7)
    assert end == pytest.approx(30.4)


def test_snap_start_moves_to_cut():
    # A cut 0.1 s before the first word: start there, not on the previous shot.
    start, _ = snap_to_cuts(10.0, 30.0, cuts=[9.9])
    assert start == pytest.approx(9.9)


def test_snap_start_uses_latest_cut_in_window():
    start, _ = snap_to_cuts(10.0, 30.0, cuts=[9.75, 9.95])
    assert start == pytest.approx(9.95)


def test_snap_end_moves_to_cut():
    # A cut 0.2 s after the last word: stop there, before the next shot flashes.
    _, end = snap_to_cuts(10.0, 30.0, cuts=[30.2])
    assert end == pytest.approx(30.2)


def test_cuts_outside_padding_are_ignored():
    start, end = snap_to_cuts(10.0, 30.0, cuts=[5.0, 20.0, 35.0])
    assert start == pytest.approx(9.7)
    assert end == pytest.approx(30.4)


def test_snap_clamps_to_video_bounds():
    start, end = snap_to_cuts(0.1, 59.9, cuts=[], video_end=60.0)
    assert start == 0.0
    assert end == 60.0


def test_snap_outer_aligns_to_nearby_scene_cut_without_crossing_neighbors():
    # Scene cuts at 9.2 (0.8s before speech) and 30.9 (0.9s after speech);
    # previous speech ended at 8.0 and next starts at 32.0.
    start, end = snap_to_cuts(
        10.0, 30.0, cuts=[9.2, 30.9], video_end=60.0,
        prev_word_end=8.0, next_word_start=32.0,
    )
    assert start == pytest.approx(9.2)
    assert end == pytest.approx(30.9)


def test_snap_never_pulls_in_neighboring_speech():
    # Neighboring word ends at 9.85 -> start must not go earlier than 9.85.
    start, end = snap_to_cuts(
        10.0, 30.0, cuts=[9.2, 30.9], video_end=60.0,
        prev_word_end=9.85, next_word_start=30.15,
    )
    assert start == pytest.approx(9.85)
    assert end == pytest.approx(30.15)
