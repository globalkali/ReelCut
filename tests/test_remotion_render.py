import pytest

from reelcut.models import Word
from reelcut.captions.remotion_render import build_props, render


def test_props_carry_video_timing_and_chunks():
    words = [Word("hello", 0.0, 0.4), Word("there", 0.4, 0.9)]
    props = build_props(
        "clip.mp4", words, "#ffe500", fps=30.0, duration=12.5, style={"characters": 18}
    )
    assert props["videoFile"] == "clip.mp4"
    assert props["highlight"] == "FFE500"
    assert props["fps"] == 30.0
    assert props["durationInSeconds"] == 12.5
    assert [w["text"] for w in props["chunks"][0]["words"]] == ["HELLO", "THERE"]


def test_render_without_node_modules_explains_the_fix(tmp_path):
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    with pytest.raises(RuntimeError, match="npm install"):
        render(clip, [], tmp_path / "out.mp4", "00E5FF", fps=30, duration=5, project=tmp_path)


def test_font_files_for_style(tmp_path):
    from reelcut.captions.remotion_render import font_files_for

    (tmp_path / "BebasNeue-400.ttf").write_bytes(b"x")
    (tmp_path / "Poppins-700.ttf").write_bytes(b"x")
    (tmp_path / "Poppins-900.ttf").write_bytes(b"x")
    files = font_files_for({"font": "Poppins", "lines": [{"font": "Bebas Neue"}]}, fonts_dir=tmp_path)
    assert {(f["family"], f["weight"]) for f in files} == {
        ("Poppins", "700"), ("Poppins", "900"), ("Bebas Neue", "400")
    }
    assert all(f["file"].startswith("fonts/") for f in files)
