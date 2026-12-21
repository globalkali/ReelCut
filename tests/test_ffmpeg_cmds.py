from pathlib import Path

import pytest

from reelcut.media.ffmpeg import burn_cmd, cut_cmd, layout_filter


def test_crop_filter_exact_size():
    f = layout_filter("crop", 1080, 1920)
    assert "scale=1080:1920:force_original_aspect_ratio=increase" in f
    assert "crop=1080:1920" in f
    assert f.endswith("[v]")


def test_blur_filter_has_boxblur_and_overlay():
    f = layout_filter("blur", 1080, 1920)
    assert "boxblur" in f
    assert "overlay=(W-w)/2:(H-h)/2" in f
    assert "force_original_aspect_ratio=decrease" in f
    assert f.endswith("[v]")


def test_unknown_layout_raises():
    with pytest.raises(ValueError):
        layout_filter("sideways")


def test_cut_cmd_seeks_before_input():
    cmd = cut_cmd(Path("in file.mp4"), 12.5, 40.0, Path("out.mp4"), "crop")
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd[cmd.index("-ss") + 1] == "12.500"
    assert cmd[cmd.index("-t") + 1] == "27.500"
    assert cmd[cmd.index("-i") + 1] == "in file.mp4"
    assert cmd[-1] == "out.mp4"


def test_cut_cmd_maps_filtered_video_and_first_audio():
    cmd = cut_cmd(Path("a.mp4"), 0, 5, Path("b.mp4"), "blur")
    maps = [cmd[i + 1] for i, a in enumerate(cmd) if a == "-map"]
    assert maps == ["[v]", "0:a:0"]


def test_burn_cmd_uses_bare_ass_name():
    cmd = burn_cmd("clip.mp4", "clip.ass", Path("C:/some dir/final.mp4"))
    assert cmd[cmd.index("-vf") + 1].startswith("ass=clip.ass")
    assert cmd[cmd.index("-i") + 1] == "clip.mp4"
    assert "+faststart" in cmd
    assert "loudnorm" in cmd[cmd.index("-af") + 1]
    assert cmd[-1] == str(Path("C:/some dir/final.mp4"))


def test_smart_layout_uses_dynamic_crop_x_expression():
    f = layout_filter("smart", 1080, 1920, crop_x="if(lt(t,2.000),0,iw-ow)")
    assert "crop=1080:1920:x='if(lt(t,2.000),0,iw-ow)':y=0" in f
    assert f.endswith("[v]")


def test_level_audio_uses_linear_loudnorm_when_peaks_allow(monkeypatch):
    from reelcut.media import ffmpeg as ffmpeg_cmds

    monkeypatch.setattr(ffmpeg_cmds, "measure_loudness", lambda *a, **k: {
        "input_i": "-20.0", "input_tp": "-9.0", "input_lra": "5.0",
        "input_thresh": "-30.0", "target_offset": "0.1"})
    f = ffmpeg_cmds.level_audio_filter(Path("x.mp4"))
    assert f.startswith("loudnorm=I=-14") and "measured_I=-20.0" in f and "linear=true" in f


def test_level_audio_limits_peaky_audio_and_corrects_gain(monkeypatch):
    from reelcut.media import ffmpeg as ffmpeg_cmds

    calls = []

    def fake(src, cwd=None, pre_filter=None):
        calls.append(pre_filter)
        if pre_filter is None:
            return {"input_i": "-20.0", "input_tp": "-0.5"}
        gain = float(pre_filter.split("volume=")[1].split("dB")[0])
        return {"input_i": str(-20.0 + 0.5 * gain), "input_tp": "-2.0"}  # limiter eats half

    monkeypatch.setattr(ffmpeg_cmds, "measure_loudness", fake)
    f = ffmpeg_cmds.level_audio_filter(Path("x.mp4"))
    gain = float(f.split("volume=")[1].split("dB")[0])
    assert "alimiter" in f and gain == 12.0          # capped at plain gain 6 + 6
    assert len(calls) <= 1 + ffmpeg_cmds.MAX_LEVEL_ROUNDS


def test_level_audio_falls_back_when_unmeasurable(monkeypatch):
    from reelcut.media import ffmpeg as ffmpeg_cmds

    monkeypatch.setattr(ffmpeg_cmds, "measure_loudness", lambda *a, **k: None)
    assert ffmpeg_cmds.level_audio_filter(Path("x.mp4")) == ffmpeg_cmds.LOUDNORM
