from types import SimpleNamespace

from reelcut.media.silence import tighten


def test_tighten_falls_back_when_command_fails(tmp_path):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"

    def failing_runner(cmd, **kwargs):
        return SimpleNamespace(returncode=1, stdout="", stderr="boom")

    assert tighten(src, dst, runner=failing_runner) == src


def test_tighten_falls_back_when_output_missing(tmp_path):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"

    def silent_runner(cmd, **kwargs):
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    assert tighten(src, dst, runner=silent_runner) == src


def test_tighten_falls_back_when_output_too_short(tmp_path):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"

    def runner(cmd, **kwargs):
        dst.write_bytes(b"y")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    assert tighten(src, dst, runner=runner, duration_of=lambda p: 1.0) == src


def test_tighten_returns_output_when_good(tmp_path):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"

    def runner(cmd, **kwargs):
        dst.write_bytes(b"y")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    assert tighten(src, dst, runner=runner, duration_of=lambda p: 25.0) == dst


def test_tighten_passes_source_and_output_to_auto_editor(tmp_path):
    src = tmp_path / "in file.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"
    seen = {}

    def runner(cmd, **kwargs):
        seen["cmd"] = cmd
        return SimpleNamespace(returncode=1, stdout="", stderr="")

    tighten(src, dst, margin=0.2, runner=runner)
    assert str(src) in seen["cmd"]
    assert str(dst) in seen["cmd"]
    assert "0.2sec" in seen["cmd"]


def test_tighten_skips_output_when_too_little_silence_removed(tmp_path):
    src = tmp_path / "in.mp4"
    src.write_bytes(b"x")
    dst = tmp_path / "out.mp4"

    def runner(cmd, **kwargs):
        dst.write_bytes(b"y")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    durations = {src: 30.0, dst: 29.8}
    assert tighten(src, dst, runner=runner, duration_of=durations.get, min_saved=0.5) == src
    assert not dst.exists()


def test_remap_words_through_cuts_shifts_times():
    from reelcut.models import Word
    from reelcut.media.silence import remap_words_through_cuts

    # Kept: 0.0 -> 2.0 (from src 0.0 -> 2.0), then silence 2.0->4.0 removed,
    # then kept: 2.0 -> 5.0 (from src 4.0 -> 7.0).
    kept_slices = [
        (0.0, 2.0, 0.0, 2.0),
        (2.0, 5.0, 4.0, 7.0),
    ]
    words = [
        Word("hello", 0.5, 1.2, speaker=0),
        Word("world", 4.5, 5.5, speaker=1),
    ]

    remapped = remap_words_through_cuts(words, kept_slices)
    assert len(remapped) == 2
    assert remapped[0].text == "hello"
    assert remapped[0].start == 0.5
    assert remapped[0].end == 1.2
    assert remapped[0].speaker == 0

    assert remapped[1].text == "world"
    # src was 4.5 -> 5.5; offset is 2.0 - 4.0 = -2.0; so 2.5 -> 3.5
    assert remapped[1].start == 2.5
    assert remapped[1].end == 3.5
    assert remapped[1].speaker == 1


def test_remap_words_through_cuts_drops_silent_words():
    from reelcut.models import Word
    from reelcut.media.silence import remap_words_through_cuts

    kept_slices = [
        (0.0, 2.0, 0.0, 2.0),
        (2.0, 5.0, 4.0, 7.0),
    ]
    words = [
        Word("first", 0.2, 0.8),
        Word("silent", 2.5, 3.5),  # falls completely in silence [2.0, 4.0]
        Word("second", 4.2, 4.8),
    ]
    remapped = remap_words_through_cuts(words, kept_slices)
    assert len(remapped) == 2
    assert [w.text for w in remapped] == ["first", "second"]


def test_parse_premiere_xml(tmp_path):
    from reelcut.media.silence import parse_premiere_xml

    xml_content = """<?xml version="1.0" encoding="utf-8"?>
<xmeml version="5">
  <sequence>
    <rate><timebase>30</timebase></rate>
    <media>
      <video>
        <track>
          <clipitem>
            <start>0</start>
            <end>60</end>
            <in>0</in>
            <out>60</out>
          </clipitem>
          <clipitem>
            <start>60</start>
            <end>120</end>
            <in>90</in>
            <out>150</out>
          </clipitem>
        </track>
      </video>
    </media>
  </sequence>
</xmeml>"""
    xml_file = tmp_path / "test.xml"
    xml_file.write_text(xml_content, encoding="utf-8")
    slices = parse_premiere_xml(xml_file)
    assert len(slices) == 2
    assert slices[0] == (0.0, 2.0, 0.0, 2.0)
    assert slices[1] == (2.0, 4.0, 3.0, 5.0)


def test_premiere_xml_ntsc_timebase(tmp_path):
    from reelcut.media.silence import parse_premiere_xml

    xml = tmp_path / "t.xml"
    xml.write_text(
        "<xmeml><sequence><rate><timebase>30</timebase><ntsc>TRUE</ntsc></rate><media><video><track>"
        "<clipitem><start>0</start><end>3000</end><in>0</in><out>3000</out></clipitem>"
        "</track></video></media></sequence></xmeml>",
        encoding="utf-8",
    )
    (start, end, s_in, s_out), = parse_premiere_xml(xml)
    assert abs(end - 100.1) < 1e-6  # 3000 frames at 29.97 fps
