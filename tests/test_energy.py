import shutil
import subprocess

import pytest

from reelcut.media.energy import EnergyProfile, cached_loudness_curve, loudness_curve
from reelcut.models import Word
from reelcut.selection.picker import pick_with_candidates

# 60 s of "speech" at -30 dB, a lively stretch at -22 dB (seconds 40-49), silence 20-24.
CURVE = [-30.0] * 20 + [-80.0] * 5 + [-30.0] * 15 + [-22.0] * 10 + [-30.0] * 10


def test_typical_level_ignores_silence():
    p = EnergyProfile(CURVE)
    assert p.typical == -30.0
    assert p.floor == -48.0


def test_lively_window_scores_higher_than_calm_one():
    p = EnergyProfile(CURVE)
    calm, lively = p.bonus(0, 10), p.bonus(40, 50)
    assert calm == 0.0
    assert lively == pytest.approx(1.5 + 0.5)  # level bonus capped + peak bonus capped


def test_quiet_window_is_penalised_but_bounded():
    p = EnergyProfile([-30.0] * 50 + [-45.0] * 10)
    assert p.bonus(50, 60) == -1.0


def test_silence_only_window_is_neutral():
    assert EnergyProfile(CURVE).bonus(20, 25) == 0.0


def test_peak_seconds_finds_the_lively_stretch():
    assert EnergyProfile(CURVE).peak_seconds(0, 60) == list(range(40, 50))


def _sentence_words(start, n_sentences, sentence_len=5.0):
    words = []
    for k in range(n_sentences):
        s = start + k * (sentence_len + 0.3)
        words += [Word("word", s, s + 1.0), Word("here", s + 1.2, s + 2.2),
                  Word("again.", s + 2.4, s + sentence_len)]
    return words


def test_picker_prefers_the_lively_moment_when_text_ties():
    words = _sentence_words(0.0, 11)  # ~58 s of identical sentences
    curve = [-30.0] * 30 + [-20.0] * 30
    plain, _ = pick_with_candidates(words, count=1, min_len=10, max_len=15, max_candidates=0)
    lively, _ = pick_with_candidates(words, count=1, min_len=10, max_len=15, max_candidates=0,
                                     energy=EnergyProfile(curve))
    assert plain[0].start < 30
    assert lively[0].start >= 30


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_loudness_curve_reads_real_audio_and_caches(tmp_path):
    src = tmp_path / "tone.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "sine=frequency=440:duration=3", "-af", "volume=0.1", str(src)],
        check=True,
    )
    curve = loudness_curve(src)
    assert len(curve) == 3
    # lavfi sine has amplitude 1/8; x0.1 = 0.0125 peak, RMS 0.0125/sqrt(2) ≈ -41 dBFS
    assert all(-42 < v < -40 for v in curve)
    cache = tmp_path / "energy.json"
    assert cached_loudness_curve(src, cache) == curve and cache.is_file()
