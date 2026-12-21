"""Audio energy: how loud and lively each second of the video is.

Raised voices, laughter and excited speech are louder than the speaker's
normal level. The picker adds a bonus for windows that are livelier than the
video's own typical speech, so a quiet podcast and a loud stream are judged
against themselves, not against each other.
"""

import json
import math
import subprocess
from pathlib import Path

SAMPLE_RATE = 8000
SILENCE_BELOW = 18.0       # dB under the median second counts as silence, not speech
DB_BONUS = 0.25            # score per dB the window sits above typical speech
MAX_LEVEL_BONUS = 1.5
MIN_LEVEL_BONUS = -1.0
PEAK_PERCENTILE = 0.90     # the loudest 10% of speech seconds are "peaks"
PEAK_BONUS_SCALE = 5.0     # score per share of seconds that are peaks...
MAX_PEAK_BONUS = 0.5       # ...up to this


def loudness_curve(video: Path) -> list[float]:
    """RMS level in dBFS for every second of `video`'s audio. Empty on failure."""
    import numpy as np

    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video),
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "-",
    ]
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return []
    out: list[float] = []
    chunk = SAMPLE_RATE * 2  # one second of 16-bit samples
    try:
        while True:
            buf = proc.stdout.read(chunk)
            if len(buf) < 2:
                break
            x = np.frombuffer(buf[: len(buf) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768.0
            rms = float(np.sqrt(np.mean(x * x))) if x.size else 0.0
            out.append(round(20 * math.log10(max(rms, 1e-5)), 2))
    finally:
        proc.stdout.close()
        proc.wait()
    return out


def cached_loudness_curve(video: Path, cache_file: Path) -> list[float]:
    """`loudness_curve`, saved next to the project and reused while the video is unchanged."""
    stat = video.stat()
    key = {"size": stat.st_size, "mtime": int(stat.st_mtime)}
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        if data.get("key") == key and isinstance(data.get("db"), list):
            return [float(v) for v in data["db"]]
    except (OSError, ValueError, TypeError):
        pass
    curve = loudness_curve(video)
    if curve:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps({"key": key, "db": curve}), encoding="utf-8")
        except OSError:
            pass
    return curve


class EnergyProfile:
    """Per-second loudness with the video's own speech level as the reference."""

    def __init__(self, curve: list[float]):
        self.curve = list(curve)
        ordered = sorted(self.curve)
        median = ordered[len(ordered) // 2] if ordered else -60.0
        self.floor = median - SILENCE_BELOW
        speech = sorted(v for v in self.curve if v > self.floor)
        self.typical = speech[len(speech) // 2] if speech else median
        self.peak = speech[min(len(speech) - 1, int(PEAK_PERCENTILE * len(speech)))] if speech else median

    def bonus(self, start: float, end: float) -> float:
        """Score bonus for `[start, end]`: livelier than typical speech scores higher."""
        a, b = max(0, int(start)), min(len(self.curve), int(math.ceil(end)))
        voiced = [v for v in self.curve[a:b] if v > self.floor]
        if len(voiced) < 2:
            return 0.0
        level = sum(voiced) / len(voiced) - self.typical
        level_bonus = max(MIN_LEVEL_BONUS, min(MAX_LEVEL_BONUS, DB_BONUS * level))
        # A typical window has ~10% peak seconds; reward only more than that.
        peaks = sum(1 for v in voiced if v >= self.peak) / len(voiced)
        expected = 1.0 - PEAK_PERCENTILE
        peak_bonus = min(MAX_PEAK_BONUS, PEAK_BONUS_SCALE * max(0.0, peaks - expected))
        return round(level_bonus + peak_bonus, 3)

    def peak_seconds(self, start: float, end: float) -> list[int]:
        """Seconds in `[start, end)` loud enough to count as peaks (emphasis moments)."""
        a, b = max(0, int(start)), min(len(self.curve), int(math.ceil(end)))
        return [i for i in range(a, b) if self.curve[i] >= self.peak and self.curve[i] > self.floor]
