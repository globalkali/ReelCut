"""Finishing audio for a rendered clip: background music, sound effects and fades.

Runs after captions are burned in, on the finished video, and copies the
picture untouched (only the audio is re-encoded), so it works the same for
both caption renderers.

- Music sits well under the speech and is ducked further while someone talks
  (a sidechain compressor keyed by the speech).
- Sound effects land on emphasis moments: a whoosh where a punch-in zoom
  starts, a soft pop on the same kind of moment when zooms are off.
- A short fade-in and fade-out stop clicks at the cut points.
- With music or effects the mix is levelled again to -14 LUFS.
"""

import re
import subprocess
import zlib
from pathlib import Path

from reelcut.media.ffmpeg import level_audio_filter, measure_loudness, probe_duration, run

from reelcut.audio import sfx as sfx_library
from reelcut.paths import MUSIC_DIR
MUSIC_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}

MUSIC_OFF = ("", "none", "off")
MUSIC_LUFS = -27.0        # music bed level before ducking (speech is at -14 LUFS)
MUSIC_FADE_IN = 1.0
DUCK = "threshold=0.04:ratio=6:attack=30:release=500"   # music drops ~6-8 dB under speech
SFX = {"zoom": ("whoosh", -13.0, 0.15), "accent": ("pop", -16.0, 0.02)}
#  moment kind: (sound category, peak level in dBFS, seconds it starts before the moment)
FADE_IN = 0.05
FADE_OUT = 0.4
FMT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"

_gain_cache: dict[tuple, float] = {}


def list_music(music_dir: Path | None = None) -> list[str]:
    folder = Path(music_dir or MUSIC_DIR)
    if not folder.is_dir():
        return []
    return sorted(
        (p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in MUSIC_EXTENSIONS),
        key=str.lower,
    )


def pick_music(choice: str | None, seed: int | str = 0, music_dir: Path | None = None) -> Path | None:
    """The track for a clip: None for off, a stable per-clip pick for "auto", else that file."""
    choice = (choice or "").strip()
    if choice.lower() in MUSIC_OFF:
        return None
    folder = Path(music_dir or MUSIC_DIR)
    if choice.lower() == "auto":
        tracks = list_music(folder)
        if not tracks:
            return None
        return folder / tracks[zlib.crc32(str(seed).encode()) % len(tracks)]
    path = folder / Path(choice).name   # never leave the music folder
    return path if path.is_file() else None


def sfx_cues(
    moments: list,
    sfx_dir: Path | None = None,
    seed: int | str = 0,
    library_dir: Path | None = None,
) -> list[tuple[float, Path, float]]:
    """`(time, file, peak_db)` for each `(t, zoomed)` emphasis moment that has a sound.

    Sounds come from the sound library (your pack first, then the built-in
    ones in `sfx_dir`); `seed` keeps the choice stable per clip.
    """
    cues = []
    for m in moments or []:
        t, zoomed = float(m[0]), bool(m[1]) if len(m) > 1 else False
        category, peak, lead = SFX["zoom" if zoomed else "accent"]
        path = sfx_library.pick(category, seed, library_dir=library_dir, bundled_dir=sfx_dir)
        if path is not None and path.is_file():
            cues.append((round(max(0.0, t - lead), 3), path, peak))
    return cues


def mix_filter(
    duration: float,
    music_gain_db: float | None,
    sfx_gains_db: list[float],
    sfx_times: list[float],
) -> str:
    """filter_complex for input 0 = clip (speech), [1 = music], then one input per effect.

    Ends in [a]: the mix, as long as the speech, faded in and out.
    """
    parts = []
    mix = ["[sp]"]
    has_music = music_gain_db is not None
    if has_music:
        parts.append(f"[0:a]{FMT},asplit=2[sp][key]")
        parts.append(f"[1:a]{FMT},volume={music_gain_db:.2f}dB,afade=t=in:d={MUSIC_FADE_IN}[bed]")
        parts.append(f"[bed][key]sidechaincompress={DUCK}[mus]")
        mix.append("[mus]")
    else:
        parts.append(f"[0:a]{FMT}[sp]")
    first_sfx = 2 if has_music else 1
    for i, (gain, t) in enumerate(zip(sfx_gains_db, sfx_times)):
        ms = int(round(t * 1000))
        parts.append(f"[{first_sfx + i}:a]{FMT},volume={gain:.2f}dB,adelay=delays={ms}:all=1[fx{i}]")
        mix.append(f"[fx{i}]")
    out_start = max(0.0, duration - FADE_OUT)
    fades = f"afade=t=in:d={FADE_IN},afade=t=out:st={out_start:.3f}:d={FADE_OUT}"
    if len(mix) == 1:
        parts.append(f"[sp]{fades}[a]")
    else:
        parts.append(f"{''.join(mix)}amix=inputs={len(mix)}:normalize=0:duration=first,{fades}[a]")
    return ";".join(parts)


def _peak_db(path: Path) -> float | None:
    result = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    m = re.search(r"max_volume:\s*(-?[\d.]+) dB", result.stderr)
    return float(m.group(1)) if m else None


def _cached(path: Path, kind: str, measure) -> float | None:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, kind)
    if key not in _gain_cache:
        value = measure(path)
        if value is None:
            return None
        _gain_cache[key] = value
    return _gain_cache[key]


def music_gain(path: Path, seconds: float) -> float | None:
    """dB that brings the part of `path` a clip plays to MUSIC_LUFS."""
    def measure(p: Path):
        data = measure_loudness(p, pre_filter=f"atrim=0:{max(1.0, seconds):.1f}")
        return float(data["input_i"]) if data else None

    level = _cached(path, f"lufs:{round(seconds)}", measure)
    return None if level is None else max(-40.0, min(20.0, MUSIC_LUFS - level))


def sfx_gain(path: Path, peak_db: float) -> float:
    peak = _cached(path, "peak", _peak_db)
    return 0.0 if peak is None else peak_db - peak


def finish_audio(
    video: Path,
    work_dir: Path,
    music: Path | None = None,
    moments: list | None = None,
    sfx: bool = False,
    on_log=None,
    seed: int | str = 0,
) -> None:
    """Mix music / effects / fades into `video`'s audio, replacing `video` in place."""
    work_dir.mkdir(parents=True, exist_ok=True)
    duration = probe_duration(video)
    if duration <= 0:
        return
    m_gain = music_gain(music, duration) if music is not None else None
    if music is not None and m_gain is None and on_log:
        on_log(f"Could not read the music file {music.name}; leaving music out.")
    cues = sfx_cues(moments or [], seed=seed) if sfx else []
    cues = [c for c in cues if c[0] < duration - 0.1]

    inputs = ["-i", str(video)]
    if m_gain is not None:
        inputs += ["-stream_loop", "-1", "-i", str(music)]
    for _, path, _ in cues:
        inputs += ["-i", str(path)]
    graph = mix_filter(
        duration,
        m_gain,
        [sfx_gain(path, peak) for _, path, peak in cues],
        [t for t, _, _ in cues],
    )
    mixed = work_dir / f"{video.stem}.mix.wav"
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
         "-filter_complex", graph, "-map", "[a]", "-t", f"{duration:.3f}",
         "-c:a", "pcm_s16le", str(mixed)])

    # Speech alone was already at -14 LUFS (fades don't change that); a new mix is levelled again.
    level = level_audio_filter(mixed) if (m_gain is not None or cues) else None
    out = work_dir / f"{video.stem}.audio.mp4"
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-i", str(video), "-i", str(mixed),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         *(["-af", level] if level else []),
         "-ar", "44100", "-ac", "2", "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", "-shortest", str(out)])
    out.replace(video)
    mixed.unlink(missing_ok=True)
    if on_log:
        bits = []
        if m_gain is not None:
            bits.append(f"music “{music.name}”")
        if cues:
            names = ", ".join(sorted({f"{p.parent.name}/{p.name}" for _, p, _ in cues}))
            bits.append(f"{len(cues)} sound effect(s) ({names})")
        bits.append("fades")
        on_log(f"{video.name}: audio — {', '.join(bits)}")
