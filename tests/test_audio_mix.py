import shutil
import subprocess

import pytest

from reelcut.audio.mix import (
    finish_audio,
    list_music,
    mix_filter,
    pick_music,
    sfx_cues,
)
from reelcut.paths import BUNDLED_SFX_DIR as SFX_DIR
from reelcut.media.ffmpeg import measure_loudness, probe_duration


def test_pick_music_off_auto_and_named(tmp_path):
    for name in ("b.mp3", "a.wav", "notes.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert list_music(tmp_path) == ["a.wav", "b.mp3"]
    assert pick_music("none", 1, tmp_path) is None
    assert pick_music("", 1, tmp_path) is None
    auto = pick_music("auto", "proj:3", tmp_path)
    assert auto is not None and auto.name in ("a.wav", "b.mp3")
    assert pick_music("auto", "proj:3", tmp_path) == auto              # stable per clip
    assert pick_music("b.mp3", 0, tmp_path).name == "b.mp3"
    assert pick_music("../b.mp3", 0, tmp_path).name == "b.mp3"         # stays in the folder
    assert pick_music("missing.mp3", 0, tmp_path) is None
    assert pick_music("auto", 0, tmp_path / "empty") is None


def test_sfx_cues_whoosh_on_zooms_pop_otherwise(tmp_path):
    # An empty pack: the built-in whoosh and pop are used.
    cues = sfx_cues([(5.0, True), (12.0, False), [0.01, False]], library_dir=tmp_path)
    names = [p.name for _, p, _ in cues]
    assert names == ["whoosh.wav", "pop.wav", "pop.wav"]
    assert cues[0][0] < 5.0                     # whoosh leads into the zoom
    assert cues[2][0] == 0.0                    # never before the clip starts


def test_mix_filter_ducks_music_under_speech_and_fades():
    g = mix_filter(30.0, -12.0, [-3.0], [5.0])
    assert "[0:a]" in g and "asplit=2[sp][key]" in g
    assert "[bed][key]sidechaincompress" in g
    assert "[2:a]" in g and "adelay=delays=5000:all=1" in g
    assert "amix=inputs=3:normalize=0:duration=first" in g
    assert "afade=t=out:st=29.600:d=0.4" in g and g.endswith("[a]")


def test_mix_filter_fades_only():
    g = mix_filter(10.0, None, [], [])
    assert "amix" not in g and "sidechaincompress" not in g
    assert g.startswith("[0:a]") and g.endswith("[a]")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_finish_audio_mixes_music_and_effects(tmp_path):
    clip = tmp_path / "clip.mp4"
    # 6 s of "speech" (a tone with on/off bursts) under a test picture.
    subprocess.run([
        "ffmpeg", "-v", "error", "-y",
        "-f", "lavfi", "-i", "testsrc=size=320x568:rate=25:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=220:duration=6",
        "-af", "volume='if(lt(mod(t,1),0.6),1,0.05)':eval=frame",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip),
    ], check=True)
    music = tmp_path / "bed.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    "anoisesrc=color=brown:duration=2:amplitude=0.5", str(music)], check=True)
    finish_audio(clip, tmp_path / "work", music=music, moments=[(2.0, True), (4.0, False)], sfx=True)

    assert abs(probe_duration(clip) - 6.0) < 0.15          # music (looped) never lengthens the clip
    loud = measure_loudness(clip)
    assert loud and abs(float(loud["input_i"]) + 14.0) < 1.5  # levelled again to -14 LUFS
    streams = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type",
                              "-of", "csv=p=0", str(clip)], capture_output=True, text=True).stdout.split()
    assert streams.count("video") == 1 and streams.count("audio") == 1


def test_bundled_sound_effects_exist():
    assert (SFX_DIR / "whoosh.wav").is_file() and (SFX_DIR / "pop.wav").is_file()


def test_sfx_cues_use_your_pack_and_stay_the_same_per_clip(tmp_path):
    for cat, names in {"whoosh": ["a.wav", "b.wav", "c.mp3"], "pop": ["p.wav"]}.items():
        (tmp_path / cat).mkdir()
        for n in names:
            (tmp_path / cat / n).write_bytes(b"x")
    moments = [(3.0, True), (6.0, True), (9.0, False)]
    cues = sfx_cues(moments, seed="proj:4", library_dir=tmp_path)
    assert [p.parent.name for _, p, _ in cues] == ["whoosh", "whoosh", "pop"]
    assert cues[0][1] == cues[1][1]                                    # one sound per clip
    assert sfx_cues(moments, seed="proj:4", library_dir=tmp_path) == cues   # stable between renders
    picked = {sfx_cues(moments, seed=f"proj:{i}", library_dir=tmp_path)[0][1].name for i in range(20)}
    assert len(picked) > 1                                             # clips get some variety
