"""Command line: one long video in, a folder of vertical captioned clips out."""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

from reelcut.media.ffmpeg import has_audio, probe_duration
from reelcut.pipeline import (
    cache_key as _cache_key,
    caption_clip,
    cut_clip,
    energy_profile,
    load_cached_transcript as _load_cached_transcript,
    pick,
    save_transcript as _save_transcript,
    transcribe_video,
)

EXIT_OK, EXIT_CLIP_FAILED, EXIT_NOTHING_TO_DO = 0, 1, 2


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="reelcut",
        description="Turn one long video into vertical, captioned short clips.",
    )
    p.add_argument("video", help="path to the long video")
    p.add_argument("--out", help="output folder (default: clips/<video name>)")
    p.add_argument("--clips", type=int, default=7, help="how many clips to make (default 7)")
    p.add_argument("--min", type=float, default=20, help="shortest clip in seconds (default 20)")
    p.add_argument("--max", type=float, default=60, help="longest clip in seconds (default 60)")
    # Transcription is a cloud API now (model chosen in the dashboard settings);
    # --model only stays so old scripts and transcript caches keep working.
    p.add_argument("--model", default="base", help=argparse.SUPPRESS)
    p.add_argument("--language", help="spoken language code, e.g. en, hi, ur (default: detect)")
    p.add_argument("--layout", choices=["auto", "smart", "split", "crop", "blur"], default="auto",
                   help="auto: smart or split per clip (default). smart: follow the active "
                        "speaker / subject per shot. split: two speakers stacked. "
                        "crop: fixed centre crop. blur: whole picture over a blurred copy")
    p.add_argument("--punch-in", choices=["off", "subtle", "strong"], default="off",
                   help="zoom in on loud emphasis moments (default off)")
    p.add_argument("--renderer", choices=["ffmpeg", "remotion"], default="ffmpeg",
                   help="caption renderer (remotion needs `npm install` in the remotion folder)")
    p.add_argument("--no-tighten", action="store_true", help="keep silences (skip Auto-Editor)")
    p.add_argument("--font", default="Arial Black", help="caption font (ffmpeg renderer)")
    p.add_argument("--highlight", default="FFE500",
                   help="active word colour, RRGGBB (default FFE500, yellow)")
    p.add_argument("--keep-work", action="store_true", help="keep intermediate files")
    args = p.parse_args(argv)
    if args.clips < 1:
        p.error("--clips must be at least 1")
    if args.min <= 0 or args.max < args.min:
        p.error("--min must be positive and --max must not be smaller than --min")
    return args


class Stage:
    """Prints 'label ... done (12.3s)' around a block."""

    def __init__(self, label: str):
        self.label = label

    def __enter__(self):
        print(f"{self.label} ...", flush=True)
        self.t0 = time.time()
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            print(f"  done ({time.time() - self.t0:.1f}s)", flush=True)
        return False


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parse_args(argv)

    video = Path(args.video).resolve()
    if not video.is_file():
        print(f"error: no such file: {video}", file=sys.stderr)
        return EXIT_NOTHING_TO_DO
    try:
        audio_ok = has_audio(video)
        video_len = probe_duration(video)
    except (RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_NOTHING_TO_DO
    if not audio_ok:
        print("error: this video has no audio track, so there is no speech to clip from.",
              file=sys.stderr)
        return EXIT_NOTHING_TO_DO

    out = (Path(args.out) if args.out else Path("clips") / video.stem).resolve()
    work = out / "_clipper_work"
    work.mkdir(parents=True, exist_ok=True)

    # 1. Transcript of the whole video (cached, because it is the slow step).
    transcriber = None

    def get_transcriber(language):
        nonlocal transcriber
        if transcriber is None:
            from reelcut.speech.transcribe import Transcriber

            with Stage("Connecting to the transcription service"):
                transcriber = Transcriber(args.model, language)
        return transcriber

    cached = _load_cached_transcript(out / "transcript.json", _cache_key(video, args.model, args.language))
    if cached:
        language, words, _ = transcribe_video(video, out, args.model, args.language, get_transcriber)
        print(f"Using saved transcript ({len(words)} words)")
    else:
        with Stage(f"Transcribing {video.name} ({video_len / 60:.1f} min)"):
            language, words, _ = transcribe_video(video, out, args.model, args.language, get_transcriber)

    if not words:
        print("error: no speech was found in this video.", file=sys.stderr)
        return EXIT_NOTHING_TO_DO

    # 2. Pick the moments.
    energy = energy_profile(video, out)
    clips, _ = pick(words, args.clips, args.min, args.max, max_candidates=0, energy=energy)
    if not clips:
        print(f"error: found no stretch of speech between {args.min:g} and {args.max:g} "
              f"seconds long. Try a smaller --min.", file=sys.stderr)
        return EXIT_NOTHING_TO_DO
    if len(clips) < args.clips:
        print(f"note: only {len(clips)} non-overlapping clips fit (asked for {args.clips}).")
    print(f"Picked {len(clips)} clips")

    # 3. Make each clip.
    made, failed = [], 0
    for n, clip in enumerate(clips, 1):
        name = f"clip_{n:02d}"
        final = out / f"{name}.mp4"
        try:
            with Stage(f"[{n}/{len(clips)}] {clip.start:.0f}s-{clip.end:.0f}s  \"{clip.text[:60]}\""):
                cut = cut_clip(
                    video,
                    clip.start,
                    clip.end,
                    words,
                    video_len,
                    work,
                    name,
                    layout=args.layout,
                    tighten_silence=not args.no_tighten,
                    get_transcriber=get_transcriber,
                    language=language,
                    punch_in=args.punch_in,
                    energy=energy,
                )
                duration = caption_clip(
                    cut.video_path,
                    cut.words,
                    final,
                    renderer=args.renderer,
                    font=args.font,
                    highlight=args.highlight,
                    work_dir=work,
                )

            made.append({
                "file": final.name,
                "start": round(cut.start, 2),
                "end": round(cut.end, 2),
                "duration": round(duration, 2),
                "score": clip.score,
                "text": clip.text,
            })
        except Exception as error:  # one bad clip must not lose the others
            failed += 1
            print(f"  FAILED {name}: {error}", file=sys.stderr)

    (out / "clips.json").write_text(
        json.dumps(made, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    if not args.keep_work:
        shutil.rmtree(work, ignore_errors=True)

    print(f"\n{len(made)} clip(s) saved in {out}")
    if failed:
        print(f"{failed} clip(s) failed, see the messages above.", file=sys.stderr)
        return EXIT_CLIP_FAILED
    return EXIT_OK
