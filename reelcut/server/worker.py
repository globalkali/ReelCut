"""Subprocess worker that runs one clipping job and emits JSON progress events.

Running each job in its own process guarantees:
1. Cancelling a job stops all FFmpeg/WhisperX work cleanly.
2. All PyTorch/WhisperX RAM is returned to the OS as soon as the job finishes.
"""

import json
import shutil
import sys
import time
from pathlib import Path

from reelcut.config import load_settings
from reelcut.media.ffmpeg import has_audio, probe_duration
from reelcut.models import Word
from reelcut.pipeline import caption_clip, cut_clip, energy_profile, make_thumbnail, pick, transcribe_video
from reelcut.server.projects import (
    DEFAULT_SETTINGS,
    _first_sentence,
    load_project,
    load_project_transcript,
    save_project,
)

EVENT_PREFIX = "__REELCUT_EVENT__:"


def _renderer(cfg: dict) -> str:
    """Caption renderer for dashboard jobs.

    The dashboard has no renderer picker, so projects saved before "auto" existed hold
    "ffmpeg" only as the old default; treat that as "auto" too, so styles that need
    Remotion (box/glow/underline/scale highlights) render the way the Studio shows them.
    """
    value = str(cfg.get("renderer") or "auto").lower()
    return "remotion" if value == "remotion" else "auto"


def _faces_file(base_copy: Path) -> Path:
    return base_copy.with_suffix(".faces.json")


def save_faces(base_copy: Path, faces: list) -> None:
    """Face boxes in the output frame, kept next to the base clip for later quality checks."""
    try:
        _faces_file(base_copy).write_text(json.dumps([list(f) for f in faces]), encoding="utf-8")
    except OSError:
        pass


def load_faces(base_copy: Path | None) -> list:
    if base_copy is None:
        return []
    try:
        return [tuple(f) for f in json.loads(_faces_file(base_copy).read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def check_quality(video: Path, duration: float, words: list[Word], faces: list, style: dict, orientation: str) -> dict | None:
    """Quality report for a finished clip; None if the check itself fails (never fails the clip)."""
    from reelcut.media.ffmpeg import ORIENTATION_DIMS
    from reelcut.quality import inspect_clip

    try:
        w, h = ORIENTATION_DIMS.get(orientation, (1080, 1920))
        return inspect_clip(video, duration, words, faces, style, w, h, orientation)
    except Exception as exc:  # noqa: BLE001
        emit("log", line=f"Quality check skipped ({exc})")
        return None


def place_captions(style: dict, faces: list, orientation: str) -> dict:
    """Move captions off faces / out of the app's UI zones, if that helps (first render only)."""
    from reelcut.media.ffmpeg import ORIENTATION_DIMS
    from reelcut.quality import suggest_caption_position

    w, h = ORIENTATION_DIMS.get(orientation, (1080, 1920))
    fix = suggest_caption_position(faces, style, w, h, orientation)
    if fix:
        emit("log", line=f"Moved captions to the {fix['valign']} so they stay clear of faces and app buttons.")
        return {**style, **fix}
    return style


def apply_audio(final: Path, work: Path, music_choice, sfx: bool, moments, seed: str) -> None:
    """Music, sound effects and fades on a finished clip. Never loses the clip on failure."""
    from reelcut.audio.mix import MUSIC_OFF, finish_audio, pick_music

    music = pick_music(music_choice, seed)
    if music is None and str(music_choice or "").strip().lower() not in MUSIC_OFF:
        emit("log", line="No music file found for this clip; add tracks to the music folder.")
    try:
        finish_audio(final, work, music=music, moments=moments, sfx=bool(sfx),
                     on_log=lambda line: emit("log", line=line), seed=seed)
    except Exception as exc:
        emit("log", line=f"Audio finishing failed ({str(exc)[:200]}); keeping the plain speech audio.")


def emit(event_type: str, data: dict | None = None, **kwargs) -> None:
    payload = {"type": event_type}
    if data and isinstance(data, dict):
        payload.update(data)
    if kwargs:
        payload.update(kwargs)
    print(EVENT_PREFIX + json.dumps(payload, ensure_ascii=False), flush=True)


DOWNLOAD_SHARE = 15.0  # % of the job's progress bar the download takes when a link is fetched first


def fetch_source(clips_root: Path, project: dict, on_progress) -> Path:
    """Download a link project's video into its folder and record it as the source."""
    from reelcut.media.download import download_video

    project_dir = clips_root / project["id"]
    project["status"] = "working"
    project["error"] = None
    save_project(clips_root, project)
    video = download_video(project["source_url"], project_dir, on_progress)
    if not has_audio(video):
        raise RuntimeError("This video has no audio track, so there is no speech to clip from.")
    project["source_path"] = str(video.resolve())
    project["duration"] = round(probe_duration(video), 2)
    if make_thumbnail(video, project_dir / "thumb.jpg"):
        project["thumbnail"] = "thumb.jpg"
    save_project(clips_root, project)
    return video


def _needs_download(project: dict) -> bool:
    source = project.get("source_path")
    return bool(project.get("source_url")) and not (source and Path(source).is_file())


def run_download_job(clips_root: Path, project_id: str) -> int:
    """Only fetch the video of a link project (the "Add only" button)."""
    t0 = time.time()
    project = load_project(clips_root, project_id)
    if project is None:
        emit("error", message=f"Project not found: {project_id}")
        return 1
    if not _needs_download(project):
        emit("done", clips=0, failed=0, elapsed=0.0)
        return 0

    def on_progress(frac: float, message: str) -> None:
        emit("progress", stage="downloading", percent=round(frac * 100, 1), message=message,
             elapsed=round(time.time() - t0, 1))

    try:
        on_progress(0.0, "Connecting to the video site...")
        video = fetch_source(clips_root, project, on_progress)
    except Exception as exc:
        project["status"] = "error"
        project["error"] = str(exc)
        save_project(clips_root, project)
        emit("error", message=str(exc), elapsed=round(time.time() - t0, 1))
        return 1
    project["status"] = "new"
    save_project(clips_root, project)
    emit("progress", stage="done", percent=100, message=f"Downloaded {video.name}",
         elapsed=round(time.time() - t0, 1))
    emit("done", clips=0, failed=0, message="Video downloaded — click Make clips when you're ready",
         elapsed=round(time.time() - t0, 1))
    return 0


def run_pipeline_job(clips_root: Path, project_id: str, settings: dict) -> int:
    t0 = time.time()
    project = load_project(clips_root, project_id)
    if project is None:
        emit("error", message=f"Project not found: {project_id}")
        return 1

    span = 0.0  # progress already used up by the download
    if _needs_download(project):
        span = DOWNLOAD_SHARE

        def on_download(frac: float, message: str) -> None:
            emit("progress", stage="downloading", percent=round(frac * span, 1), message=message,
                 elapsed=round(time.time() - t0, 1))

        try:
            on_download(0.0, "Connecting to the video site...")
            fetch_source(clips_root, project, on_download)
        except Exception as exc:
            project["status"] = "error"
            project["error"] = str(exc)
            save_project(clips_root, project)
            emit("error", message=str(exc), elapsed=round(time.time() - t0, 1))
            return 1

    source = project.get("source_path")
    if not source or not Path(source).is_file():
        project["status"] = "error"
        project["error"] = f"Source video not found: {source}"
        save_project(clips_root, project)
        emit("error", message=project["error"])
        return 1

    video = Path(source).resolve()
    project_dir = clips_root / project_id
    work = project_dir / "_clipper_work"
    base_dir = project_dir / "base"
    work.mkdir(parents=True, exist_ok=True)
    base_dir.mkdir(parents=True, exist_ok=True)

    cfg = {**DEFAULT_SETTINGS, **(project.get("settings") or {}), **(settings or {})}
    project["settings"] = cfg
    project["status"] = "working"
    project["error"] = None
    save_project(clips_root, project)

    def progress(stage: str, percent: float, message: str, **extra) -> None:
        emit(
            "progress",
            stage=stage,
            percent=round(span + max(0.0, min(100.0, percent)) * (100.0 - span) / 100.0, 1),
            message=message,
            elapsed=round(time.time() - t0, 1),
            **extra,
        )

    try:
        progress("inspecting", 2, f"Inspecting {video.name}...")
        if not has_audio(video):
            raise RuntimeError("This video has no audio track, so there is no speech to clip from.")
        video_len = probe_duration(video)
        project["duration"] = round(video_len, 2)
        if not project.get("thumbnail"):
            if make_thumbnail(video, project_dir / "thumb.jpg"):
                project["thumbnail"] = "thumb.jpg"
        save_project(clips_root, project)

        transcriber = None

        def get_transcriber(language):
            nonlocal transcriber
            if transcriber is None:
                progress("connecting_api", 8, "Initializing speech transcription API...")
                from reelcut.speech.transcribe import Transcriber

                transcriber = Transcriber(cfg["model"], language, clips_root=clips_root)
            return transcriber

        progress("transcribing", 12, f"Transcribing {video.name} ({video_len / 60:.1f} min)...")
        language, words, from_cache = transcribe_video(
            video,
            project_dir,
            model=cfg["model"],
            language=cfg.get("language") or None,
            get_transcriber=get_transcriber,
        )
        if from_cache:
            emit("log", line=f"Using saved transcript ({len(words)} words)")
        else:
            emit("log", line=f"Transcribed {len(words)} words (language: {language or 'unknown'})")

        project["language"] = language
        project["word_count"] = len(words)
        save_project(clips_root, project)

        if not words:
            raise RuntimeError("No speech was found in this video.")

        settings = load_settings(clips_root)
        gemini_key = (settings.get("gemini_api_key") or "").strip() or None
        analysis_file = project_dir / "analysis.json"

        progress("energy", 42, "Measuring audio energy...")
        energy = energy_profile(video, project_dir, on_event=emit)

        progress("picking", 45, "Scoring transcript windows and picking best moments...")
        picked, runner_ups = pick(
            words,
            count=int(cfg["clips"]),
            min_len=float(cfg["min"]),
            max_len=float(cfg["max"]),
            max_candidates=15,
            gemini_key=gemini_key,
            analysis_cache_file=analysis_file,
            on_event=emit,
            energy=energy,
        )
        if not picked:
            raise RuntimeError(
                f"Found no stretch of speech between {cfg['min']} and {cfg['max']} seconds. "
                "Try lowering the minimum length."
            )

        project["candidates"] = [
            {
                "start": round(c.start, 2),
                "end": round(c.end, 2),
                "duration": round(c.duration, 2),
                "score": c.score,
                "text": c.text,
                "ai_score": c.ai_score,
                "reason": c.reason,
                "title": c.title,
                "description": c.description,
                "hashtags": list(c.hashtags) if c.hashtags else [],
            }
            for c in runner_ups
        ]
        # Reset clip list for fresh run while preserving nothing stale on disk.
        project["clips"] = []
        save_project(clips_root, project)
        emit("log", line=f"Picked {len(picked)} clip(s) (+ {len(runner_ups)} runner-up candidates)")

        made_legacy = []
        failed = 0
        total = len(picked)
        for idx, clip in enumerate(picked, 1):
            base_pct = 48.0 + (idx - 1) * (48.0 / total)
            name = f"clip_{idx:02d}"
            final = project_dir / f"{name}.mp4"
            base_copy = base_dir / f"{name}.mp4"

            progress(
                "clipping",
                base_pct,
                f"Making clip {idx} of {total} ({clip.start:.0f}s–{clip.end:.0f}s)...",
                clip_index=idx,
                clip_total=total,
            )
            try:
                cut = cut_clip(
                    video,
                    clip.start,
                    clip.end,
                    words,
                    video_len,
                    work,
                    name,
                    layout=cfg["layout"],
                    tighten_silence=bool(cfg["tighten"]),
                    get_transcriber=get_transcriber,
                    language=language,
                    orientation=cfg.get("orientation", "9:16"),
                    punch_in=str(cfg.get("punch_in") or "off"),
                    energy=energy,
                )
                # Keep un-captioned base clip on disk so future caption/style edits re-render fast.
                shutil.copyfile(cut.video_path, base_copy)
                save_faces(base_copy, cut.faces)
                orientation = cfg.get("orientation", "9:16")
                style = place_captions(
                    {
                        "font": cfg["font"],
                        "highlight": cfg["highlight"],
                        "font_size": int(cfg.get("font_size", 88)),
                    },
                    cut.faces,
                    orientation,
                )

                progress(
                    "captioning",
                    base_pct + (24.0 / total),
                    f"Burning captions on clip {idx} of {total}...",
                    clip_index=idx,
                    clip_total=total,
                )
                duration = caption_clip(
                    cut.video_path,
                    cut.words,
                    final,
                    renderer=_renderer(cfg),
                    font=cfg["font"],
                    highlight=cfg["highlight"],
                    font_size=int(cfg.get("font_size", 88)),
                    work_dir=work,
                    style=style,
                    orientation=orientation,
                )
                music_choice = cfg.get("music") or "none"
                sfx_on = bool(cfg.get("sfx"))
                apply_audio(final, work, music_choice, sfx_on, cut.moments, f"{project_id}:{idx}")
                progress(
                    "checking",
                    base_pct + (40.0 / total),
                    f"Checking clip {idx} of {total}...",
                    clip_index=idx,
                    clip_total=total,
                )
                quality = check_quality(final, duration, cut.words, cut.faces, style, orientation)
                thumb_rel = f"thumbs/{name}.jpg"
                thumb_ok = make_thumbnail(final, project_dir / thumb_rel, at_seconds=1.5, width=360)

                clip_record = {
                    "id": idx,
                    "file": final.name,
                    "base_file": f"base/{base_copy.name}",
                    "thumbnail": thumb_rel if thumb_ok else None,
                    "start": round(cut.start, 2),
                    "end": round(cut.end, 2),
                    "duration": round(duration, 2),
                    "score": clip.score,
                    "text": clip.text,
                    "words": [
                        [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
                        for w in cut.words
                    ],
                    "tightened": cut.tightened,
                    "layout": cfg["layout"],
                    "layout_used": cut.layout,
                    "punch_in": str(cfg.get("punch_in") or "off"),
                    "music": music_choice,
                    "sfx": sfx_on,
                    "moments": [list(m) for m in cut.moments],
                    "orientation": orientation,
                    "style": style,
                    "quality": quality,
                    "status": "new",
                    "title": clip.title or _first_sentence(clip.text),
                    "description": clip.description or "",
                    "hashtags": list(clip.hashtags) if clip.hashtags else [],
                    "ai_score": clip.ai_score,
                    "reason": clip.reason,
                    "planned_day": None,
                    "posted": False,
                    "rendered_at": int(time.time()),
                }
                project["clips"].append(clip_record)
                save_project(clips_root, project)

                made_legacy.append({
                    "file": final.name,
                    "start": clip_record["start"],
                    "end": clip_record["end"],
                    "duration": clip_record["duration"],
                    "score": clip.score,
                    "text": clip.text,
                })
                emit("clip_done", clip=clip_record, done=idx, total=total, elapsed=round(time.time() - t0, 1))
                emit("log", line=f"Finished {name}.mp4 ({duration:.1f}s)")
            except Exception as clip_err:
                failed += 1
                emit("log", line=f"FAILED {name}: {clip_err}")

        (project_dir / "clips.json").write_text(
            json.dumps(made_legacy, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        shutil.rmtree(work, ignore_errors=True)

        if made_legacy:
            project["status"] = "ready"
            project["error"] = f"{failed} clip(s) failed" if failed else None
            save_project(clips_root, project)
            progress("done", 100, f"Done — {len(made_legacy)} clip(s) ready")
            emit("done", clips=len(made_legacy), failed=failed, elapsed=round(time.time() - t0, 1))
            return 0
        else:
            raise RuntimeError("All clips failed to render. Check the log for details.")
    except Exception as error:
        shutil.rmtree(work, ignore_errors=True)
        project = load_project(clips_root, project_id) or project
        project["status"] = "ready" if project.get("clips") else "error"
        project["error"] = str(error)
        save_project(clips_root, project)
        emit("error", message=str(error), elapsed=round(time.time() - t0, 1))
        return 1


def run_render_clip_job(
    clips_root: Path, project_id: str, clip_id: int, recut: bool = False
) -> int:
    """Re-render a single clip (fast caption-only burn when base clip exists, else full re-cut)."""
    t0 = time.time()
    project = load_project(clips_root, project_id)
    if project is None:
        emit("error", message=f"Project not found: {project_id}")
        return 1

    clip = next((c for c in project.get("clips", []) if c.get("id") == clip_id), None)
    if clip is None:
        emit("error", message=f"Clip #{clip_id} not found")
        return 1

    project_dir = clips_root / project_id
    work = project_dir / "_clipper_work"
    base_dir = project_dir / "base"
    work.mkdir(parents=True, exist_ok=True)
    base_dir.mkdir(parents=True, exist_ok=True)

    cfg = {**DEFAULT_SETTINGS, **(project.get("settings") or {})}
    name = Path(clip["file"]).stem
    final = project_dir / clip["file"]
    base_rel = clip.get("base_file")
    base_path = (project_dir / base_rel) if base_rel else None
    music_choice = clip.get("music", cfg.get("music")) or "none"
    sfx_on = bool(clip.get("sfx", cfg.get("sfx")))
    # Clips made before sound effects existed have no emphasis moments yet: find them with a re-cut.
    needs_cut = recut or base_path is None or not base_path.is_file() or (sfx_on and clip.get("moments") is None)

    def progress(stage: str, percent: float, message: str) -> None:
        emit(
            "progress",
            stage=stage,
            percent=round(percent, 1),
            message=message,
            elapsed=round(time.time() - t0, 1),
            clip_index=1,
            clip_total=1,
        )

    try:
        if needs_cut:
            source = project.get("source_path")
            if not source or not Path(source).is_file():
                raise RuntimeError(
                    "Cannot re-cut this clip because the original source video is missing or moved."
                )
            video = Path(source).resolve()
            video_len = probe_duration(video)
            transcript = load_project_transcript(clips_root, project_id)
            all_words = (
                # Words are [text, start, end] or, with diarization, [text, start, end, speaker].
                [
                    Word(w[0], w[1], w[2], w[3] if len(w) > 3 else None)
                    for w in transcript["words"]
                    if len(w) >= 3
                ]
                if transcript
                else []
            )

            transcriber = None

            def get_transcriber(language):
                nonlocal transcriber
                if transcriber is None:
                    progress("connecting_api", 20, "Initializing speech transcription API...")
                    from reelcut.speech.transcribe import Transcriber

                    transcriber = Transcriber(cfg["model"], language, clips_root=clips_root)
                return transcriber

            progress("cutting", 15, f"Cutting & reframing clip #{clip_id} ({clip['start']:.1f}s–{clip['end']:.1f}s)...")
            orientation = clip.get("orientation") or cfg.get("orientation", "9:16")
            punch_in = str(clip.get("punch_in") or cfg.get("punch_in") or "off")
            energy = (
                energy_profile(video, project_dir, on_event=emit) if punch_in != "off" or sfx_on else None
            )
            cut = cut_clip(
                video,
                float(clip["start"]),
                float(clip["end"]),
                all_words,
                video_len,
                work,
                name,
                layout=clip.get("layout") or cfg["layout"],
                tighten_silence=bool(clip.get("tightened", cfg["tighten"])),
                get_transcriber=get_transcriber,
                language=project.get("language") or cfg.get("language"),
                snap_edges=False,
                orientation=orientation,
                punch_in=punch_in,
                energy=energy,
            )
            base_copy = base_dir / f"{name}.mp4"
            shutil.copyfile(cut.video_path, base_copy)
            save_faces(base_copy, cut.faces)
            faces = cut.faces
            clip["base_file"] = f"base/{base_copy.name}"
            clip["start"] = round(cut.start, 2)
            clip["end"] = round(cut.end, 2)
            clip["tightened"] = cut.tightened
            clip["orientation"] = orientation
            clip["layout_used"] = cut.layout
            clip["moments"] = [list(m) for m in cut.moments]
            clip_words = cut.words
            clip["words"] = [
                [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
                for w in clip_words
            ]
            clip["text"] = " ".join(w.text for w in clip_words) or clip.get("text", "")
            base_video = base_copy
        else:
            assert base_path is not None
            base_video = base_path
            faces = load_faces(base_path)
            raw_words = clip.get("words") or []
            clip_words = [
                Word(
                    text=str(w[0]).strip(),
                    start=float(w[1]),
                    end=float(w[2]),
                    speaker=int(w[3]) if len(w) > 3 and w[3] is not None else None,
                )
                for w in raw_words
                if len(w) >= 3 and str(w[0]).strip()
            ]
            clip["text"] = " ".join(w.text for w in clip_words) or clip.get("text", "")

        style = clip.get("style") or {}
        font = style.get("font") or cfg["font"]
        highlight = style.get("highlight") or cfg["highlight"]
        font_size = int(style.get("font_size") or cfg.get("font_size", 88))

        orientation = clip.get("orientation") or cfg.get("orientation", "9:16")
        progress("captioning", 65, f"Burning captions on clip #{clip_id}...")
        duration = caption_clip(
            base_video,
            clip_words,
            final,
            renderer=_renderer(cfg),
            font=font,
            highlight=highlight,
            font_size=font_size,
            work_dir=work,
            style=style,
            orientation=orientation,
        )
        progress("audio", 82, f"Mixing audio for clip #{clip_id}...")
        apply_audio(final, work, music_choice, sfx_on, clip.get("moments") or [], f"{project_id}:{clip_id}")
        clip["music"] = music_choice
        clip["sfx"] = sfx_on

        progress("checking", 90, f"Checking clip #{clip_id}...")
        clip["quality"] = check_quality(final, duration, clip_words, faces, style, orientation)
        thumb_rel = f"thumbs/{name}.jpg"
        thumb_ok = make_thumbnail(final, project_dir / thumb_rel, at_seconds=min(1.5, duration * 0.25), width=360)
        clip["duration"] = round(duration, 2)
        if thumb_ok:
            clip["thumbnail"] = thumb_rel
        clip["rendered_at"] = int(time.time())
        project["status"] = "ready"
        save_project(clips_root, project)

        # Keep legacy clips.json in sync too.
        legacy = [
            {
                "file": c["file"],
                "start": c["start"],
                "end": c["end"],
                "duration": c["duration"],
                "score": c.get("score", 0.0),
                "text": c.get("text", ""),
            }
            for c in project.get("clips", [])
        ]
        (project_dir / "clips.json").write_text(
            json.dumps(legacy, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        shutil.rmtree(work, ignore_errors=True)

        emit("clip_done", clip=clip, done=1, total=1, elapsed=round(time.time() - t0, 1))
        progress("done", 100, f"Clip #{clip_id} rendered ({duration:.1f}s)")
        emit("done", clips=1, failed=0, elapsed=round(time.time() - t0, 1))
        return 0
    except Exception as error:
        shutil.rmtree(work, ignore_errors=True)
        emit("error", message=str(error), elapsed=round(time.time() - t0, 1))
        return 1


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = sys.argv[1:] if argv is None else argv
    if len(args) < 3:
        print("usage: python -m reelcut.server.worker <clips_root> <project_id> <settings_json>", file=sys.stderr)
        return 2
    clips_root = Path(args[0]).resolve()
    project_id = args[1]
    settings = json.loads(args[2])
    if settings.get("__job_kind") == "download":
        return run_download_job(clips_root, project_id)
    if settings.get("__job_kind") == "render_clip":
        return run_render_clip_job(
            clips_root,
            project_id,
            int(settings["__clip_id"]),
            recut=bool(settings.get("__recut", False)),
        )
    return run_pipeline_job(clips_root, project_id, settings)


if __name__ == "__main__":
    sys.exit(main())
