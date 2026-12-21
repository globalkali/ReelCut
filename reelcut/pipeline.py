"""Reusable clipping pipeline steps shared by the CLI and the local dashboard worker."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from reelcut.captions.ass import build_ass
from reelcut.media.ffmpeg import (
    ORIENTATION_DIMS,
    burn_cmd,
    cut_cmd,
    layout_filter,
    level_audio_filter,
    probe_duration,
    probe_fps,
    run,
)
from reelcut.models import Clip, Word
from reelcut.selection.picker import pick_with_candidates
from reelcut.framing.punchin import ZOOM, add_punch_ins, punch_in_ranges
from reelcut.framing.reframe import Framing, plan_framing
from reelcut.media.scenes import detect_cuts, snap_to_cuts
from reelcut.media.silence import get_kept_slices, remap_times_through_cuts, remap_words_through_cuts, tighten
from reelcut.speech.timing import clean_words, words_in_range

EventCallback = Callable[[str, dict], None]


def _emit(on_event: EventCallback | None, kind: str, **payload) -> None:
    if on_event is not None:
        on_event(kind, payload)


def cache_key(video: Path, model: str, language: str | None) -> dict:
    stat = video.stat()
    return {
        "size": stat.st_size,
        "mtime": int(stat.st_mtime),
        "model": model,
        "language": language,
    }


def load_cached_transcript(cache: Path, key: dict) -> tuple[str | None, list[Word]] | None:
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        if data.get("key") != key:
            return None
        return data.get("language"), [
            Word(w[0], w[1], w[2], w[3] if len(w) > 3 else None)
            for w in data["words"]
        ]
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


def load_any_transcript(cache: Path) -> tuple[str | None, list[Word]] | None:
    """Load saved transcript regardless of source file stat (for existing/moved projects)."""
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
        return data.get("language"), [
            Word(w[0], w[1], w[2], w[3] if len(w) > 3 else None)
            for w in data["words"]
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_transcript(cache: Path, key: dict, language: str | None, words: list[Word]) -> None:
    cache.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "version": 2,
        "key": key,
        "language": language,
        "words": [
            [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
            for w in words
        ],
    }
    tmp = cache.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache)


def transcribe_video(
    video: Path,
    out_dir: Path,
    model: str = "base",
    language: str | None = None,
    get_transcriber: Callable[[str | None], object] | None = None,
    on_event: EventCallback | None = None,
) -> tuple[str | None, list[Word], bool]:
    """Return `(language, cleaned_words, from_cache)` for `video`."""
    cache = out_dir / "transcript.json"
    key = cache_key(video, model, language)
    cached = load_cached_transcript(cache, key)
    if cached:
        lang, words = cached
        words = clean_words(words)
        _emit(on_event, "transcript_cached", words=len(words), language=language or lang)
        return language or lang, words, True

    if get_transcriber is None:
        from reelcut.speech.transcribe import Transcriber

        transcriber = Transcriber(model, language)
    else:
        transcriber = get_transcriber(language)

    _emit(on_event, "transcribing_start", model=model)
    words = transcriber.words(video)
    detected = getattr(transcriber, "language", language)
    save_transcript(cache, key, detected, words)
    _emit(on_event, "transcribing_done", words=len(words), language=language or detected)
    return language or detected, words, False


def pick(
    words: list[Word],
    count: int = 7,
    min_len: float = 20,
    max_len: float = 60,
    max_candidates: int = 15,
    gemini_key: str | None = None,
    analysis_cache_file: Path | None = None,
    on_event: EventCallback | None = None,
    energy=None,
) -> tuple[list[Clip], list[Clip]]:
    """Pick the top non-overlapping clips plus runner-up candidates.

    If gemini_key is provided, uses hybrid scoring (0.6 AI + 0.4 Heuristic),
    tightens sentence boundaries, and generates social post kits.
    `energy` (an `energy.EnergyProfile`) rewards livelier-than-usual moments.
    """
    if gemini_key:
        from reelcut.selection.llm import hybrid_pick_and_enrich

        picked_dicts, runner_dicts = hybrid_pick_and_enrich(
            words,
            count=count,
            min_len=min_len,
            max_len=max_len,
            gemini_key=gemini_key,
            analysis_cache_file=analysis_cache_file,
            on_event=on_event,
            max_runner_ups=max_candidates,
            energy=energy,
        )

        def _to_clip(d: dict) -> Clip:
            return Clip(
                start=d["start"],
                end=d["end"],
                score=d["score"],
                text=d["text"],
                ai_score=d.get("ai_score"),
                reason=d.get("reason"),
                title=d.get("title"),
                description=d.get("description"),
                hashtags=tuple(d.get("hashtags") or ()),
            )

        return [_to_clip(d) for d in picked_dicts], [_to_clip(d) for d in runner_dicts]

    return pick_with_candidates(
        words, count=count, min_len=min_len, max_len=max_len, max_candidates=max_candidates,
        energy=energy,
    )


def energy_profile(video: Path, out_dir: Path, on_event: EventCallback | None = None):
    """Loudness per second of `video` as an EnergyProfile (cached), or None if unreadable."""
    from reelcut.media.energy import EnergyProfile, cached_loudness_curve

    try:
        curve = cached_loudness_curve(video, out_dir / "energy.json")
    except Exception as exc:  # noqa: BLE001
        _emit(on_event, "log", line=f"Audio energy skipped ({exc})")
        return None
    return EnergyProfile(curve) if curve else None


@dataclass
class CutResult:
    video_path: Path
    start: float
    end: float
    tightened: bool
    words: list[Word]
    layout: str = "crop"
    # (t, x, y, w, h) face boxes in the output frame, clip time (after silence removal)
    faces: list[tuple[float, float, float, float, float]] = field(default_factory=list)
    # (t, zoomed) emphasis moments in clip time, for sound effects; zoomed = a punch-in starts there
    moments: list[tuple[float, bool]] = field(default_factory=list)


def cut_clip(
    video: Path,
    clip_start: float,
    clip_end: float,
    all_words: list[Word],
    video_len: float,
    work_dir: Path,
    name: str,
    layout: str = "smart",
    tighten_silence: bool = True,
    get_transcriber: Callable[[str | None], object] | None = None,
    language: str | None = None,
    snap_edges: bool = True,
    on_event: EventCallback | None = None,
    orientation: str = "9:16",
    punch_in: str = "off",
    energy=None,
) -> CutResult:
    """Cut `[clip_start, clip_end]` reframed to orientation, optionally removing silences.

    `punch_in` (off|subtle|strong) zooms in on loud emphasis moments found in `energy`.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    cuts = detect_cuts(video, clip_start - 2, clip_end + 2)

    if snap_edges:
        prev_end = max((w.end for w in all_words if w.start < clip_start - 1e-3), default=0.0)
        next_start = min((w.start for w in all_words if w.end > clip_end + 1e-3), default=video_len)
        start, end = snap_to_cuts(
            clip_start,
            clip_end,
            cuts,
            video_end=video_len,
            prev_word_end=prev_end,
            next_word_start=next_start,
        )
    else:
        start = max(0.0, clip_start)
        end = min(video_len, clip_end)

    width, height = ORIENTATION_DIMS.get(orientation, (1080, 1920))
    _emit(on_event, "framing", name=name, layout=layout)
    try:
        framing = plan_framing(
            video, start, end, cuts, words_in_range(all_words, start, end),
            layout=layout, width=width, height=height,
        )
    except Exception as exc:  # framing must never lose the clip
        _emit(on_event, "log", line=f"Framing analysis failed ({exc}); using a centre crop.")
        framing = Framing("crop" if layout in ("auto", "smart", "split") else layout, None)
    graph = framing.filter
    moments: list[tuple[float, bool]] = []
    if energy is not None:
        ranges = punch_in_ranges(all_words, energy.peak_seconds(start, end), start, end)
        zoomed = punch_in in ZOOM and framing.layout in ("smart", "crop")
        if ranges and zoomed:
            graph = add_punch_ins(
                graph or layout_filter(framing.layout, width=width, height=height),
                width, height, ranges, punch_in,
            )
            _emit(on_event, "log", line=f"{name}: {len(ranges)} punch-in zoom(s)")
        moments = [(a, zoomed) for a, _ in ranges]
    raw = work_dir / f"{name}_raw.mp4"
    _emit(on_event, "cutting", name=name, start=start, end=end, layout=framing.layout)
    run(cut_cmd(video, start, end, raw, framing.layout, orientation=orientation,
                filter_complex=graph))

    if tighten_silence:
        _emit(on_event, "tightening", name=name)
        tight = tighten(raw, work_dir / f"{name}_tight.mp4", min_saved=0.5)
    else:
        tight = raw

    tightened = tight != raw
    clip_words = words_in_range(all_words, start, end)
    slices: list = []
    if tightened:
        slices = get_kept_slices(raw)
        if slices:
            clip_words = remap_words_through_cuts(clip_words, slices)
        else:
            _emit(on_event, "realigning", name=name)
            if get_transcriber is None:
                from reelcut.speech.transcribe import Transcriber

                transcriber = Transcriber("base", language)
            else:
                transcriber = get_transcriber(language)
            clip_words = transcriber.words(tight)

    faces = framing.faces
    if tightened and slices:
        faces = remap_times_through_cuts(faces, slices)
        moments = remap_times_through_cuts(moments, slices)
    elif tightened:
        moments = []   # no timeline to move them through; better none than misplaced
    return CutResult(
        video_path=tight,
        start=start,
        end=end,
        tightened=tightened,
        words=clip_words,
        layout=framing.layout,
        faces=faces,
        moments=[(round(t, 3), bool(z)) for t, z in moments],
    )


def caption_clip(
    base_video: Path,
    clip_words: list[Word],
    dst: Path,
    renderer: str = "ffmpeg",
    font: str = "Arial Black",
    highlight: str = "FFE500",
    font_size: int = 88,
    work_dir: Path | None = None,
    on_event: EventCallback | None = None,
    style: dict | None = None,
    orientation: str = "9:16",
) -> float:
    """Burn captions onto `base_video`, writing `dst`, and return final duration."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    from reelcut.captions.ass import preferred_renderer

    auto = not renderer or renderer == "auto"
    chosen_renderer = preferred_renderer(style) if auto else renderer

    if chosen_renderer == "remotion":
        from reelcut.captions.remotion_render import is_installed

        if not is_installed():
            if not auto:
                raise RuntimeError(
                    "The Remotion renderer is not installed. Run `npm install` in the remotion folder."
                )
            _emit(on_event, "log", line="Animated caption style needs Remotion, which is not "
                  "installed; using the fast FFmpeg renderer instead.")
            chosen_renderer = "ffmpeg"

    _emit(on_event, "captioning", dst=dst.name, renderer=chosen_renderer)

    if chosen_renderer == "remotion":
        from reelcut.captions.remotion_render import render

        try:
            render(
                base_video,
                clip_words,
                dst,
                highlight,
                fps=probe_fps(base_video),
                duration=probe_duration(base_video),
                style=style,
                orientation=orientation,
                normalize_audio=True,
            )
            return probe_duration(dst)
        except Exception as exc:
            if not auto:
                raise
            # A failed animated render should not lose the clip: fall back to FFmpeg.
            _emit(on_event, "log", line=f"Remotion render failed ({str(exc)[:200]}); "
                  "using the fast FFmpeg renderer instead.")

    cwd = work_dir or base_video.parent
    cwd.mkdir(parents=True, exist_ok=True)
    # Ensure source video and .ass file sit in the same cwd so `ass=` gets a bare name.
    src_name = base_video.name
    if base_video.parent.resolve() != cwd.resolve():
        import shutil

        # Always overwrite: a leftover copy from an earlier render would be a stale cut.
        shutil.copyfile(base_video, cwd / src_name)
    ass_name = f"{dst.stem}.ass"
    dims = ORIENTATION_DIMS.get(orientation, (1080, 1920))
    (cwd / ass_name).write_text(
        build_ass(
            clip_words,
            width=dims[0],
            height=dims[1],
            font=font,
            font_size=font_size,
            highlight=highlight,
            style=style,
        ),
        encoding="utf-8",
    )
    audio_filter = level_audio_filter(cwd / src_name)
    run(burn_cmd(src_name, ass_name, dst, cwd=cwd, audio_filter=audio_filter), cwd=cwd)
    return probe_duration(dst)


def make_thumbnail(video: Path, dst: Path, at_seconds: float | None = None, width: int = 480) -> Path | None:
    """Extract a clean JPEG thumbnail from `video` into `dst`. Returns None on failure."""
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        if at_seconds is None:
            dur = probe_duration(video)
            at_seconds = min(2.0, max(0.0, dur * 0.2))
        result = subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-ss", f"{max(0.0, at_seconds):.2f}",
                "-i", str(video),
                "-vframes", "1",
                "-vf", f"scale={width}:-2",
                "-q:v", "4",
                str(dst),
            ],
            capture_output=True, text=True, errors="replace",
        )
        if result.returncode == 0 and dst.is_file():
            return dst
    except Exception:
        pass
    return None
