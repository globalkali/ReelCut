# Architecture

How ReelCut is put together, and where to look when you want to change or debug something.

## The flow

```
video file or link
   │
   ├─ media/download.py        link → source.mp4 (yt-dlp)
   ▼
speech/transcribe.py           audio → timed words (Deepgram, ElevenLabs or Groq)   cached in transcript.json
speech/timing.py               clean up word timings
   ▼
selection/picker.py            score every passage, pick the best moments
selection/llm.py               optional second opinion from Gemini
   ▼   for each clip:
media/ffmpeg.py                cut the clip
framing/faces.py + speakers.py find faces, work out who is talking
framing/reframe.py             plan the 9:16 framing per shot (smart / split / crop / blur)
framing/punchin.py             punch-in zooms on loud moments
media/silence.py               remove dead air (Auto-Editor)
   ▼
captions/ass.py                word-by-word captions burned in by FFmpeg
captions/remotion_render.py    or animated captions with Remotion (captions/remotion/)
   ▼
audio/mix.py                   music (ducked under speech), sound effects, fades, loudness
audio/sfx.py                   picks each sound from library/sfx/ or the built-in ones
   ▼
quality.py                     checks: black or frozen frames, loudness, captions over faces
```

`pipeline.py` holds the steps above as reusable functions (`transcribe_video`, `pick`,
`cut_clip`, `caption_clip`, ...). Both front ends call them:

- **Command line**: `cli.py` runs the whole flow once and writes the clips.
- **Dashboard**: `server/app.py` (HTTP API) → `server/jobs.py` (queue, one job at a time) →
  `server/worker.py`, which runs each job in its own process and reports progress as
  `__REELCUT_EVENT__:` JSON lines. `server/projects.py` stores each project in
  `clips/<project>/project.json`.

## Package map

| Folder | What lives there |
|---|---|
| `reelcut/paths.py` | Every file and folder location. Change a path here, not in the modules. |
| `reelcut/config.py` | Settings and API keys (`clips/settings.json`, environment variables). |
| `reelcut/models.py` | Shared data types: `Word`, `Sentence`, `Clip`. |
| `reelcut/media/` | Anything that shells out to FFmpeg or other media tools. |
| `reelcut/speech/` | Transcription providers and word-timing cleanup. |
| `reelcut/selection/` | Choosing and ranking the moments. |
| `reelcut/framing/` | Faces, speakers and 9:16 framing. |
| `reelcut/captions/` | Both caption renderers. The Remotion Node project is in `captions/remotion/`. |
| `reelcut/audio/` | Music, sound-effect library and the final audio mix. |
| `reelcut/server/` | Dashboard backend only; the clipping logic itself is not here. |
| `reelcut/assets/` | Fonts, built-in sounds and the YuNet face model, shipped with the code. |
| `web/` | Dashboard frontend (React + TypeScript + Vite). |
| `tests/` | Tests, mostly one file per module (`test_reframe.py`, `test_audio_mix.py`, ...). |

Imports are absolute (`from reelcut.media.ffmpeg import cut_cmd`), so you can always see
where a name comes from.

## Debugging

- **A dashboard job fails**: open the job's log in the dashboard. Every step logs what it
  did; the audio step names the exact sound files it used. To run a job by hand and see
  the full traceback:
  `python -m reelcut.server.worker clips "<project id>" "{}"`
- **A step looks wrong**: run that step's tests, for example
  `python -m pytest tests/test_reframe.py -q`.
- **Keep the intermediate files**: `reelcut video.mp4 --keep-work` keeps every cut,
  framed and captioned stage in `clips/<video>/_clipper_work/`.
- **Check a path**: `python -c "from reelcut import paths; print(paths.CLIPS_DIR)"`.

## Common changes

| To... | Edit |
|---|---|
| Change how clips are scored | Constants at the top of `selection/picker.py` |
| Add a caption style | `web/src/captionPresets.ts` (dashboard) and `captions/ass.py` |
| Add sound effects | Drop files into `library/sfx/<category>/`; no code needed |
| Add a sound category | `CATEGORIES` in `audio/sfx.py` |
| Use a sound on a new kind of moment | `SFX` in `audio/mix.py` |
| Add a transcription provider | `speech/transcribe.py` (a `transcribe_<name>()` + an entry in `PROVIDERS`), `config.py`, and `PROVIDERS` in `web/src/components/SettingsModal.tsx` |
| Add a framing layout | `framing/reframe.py` and `media/ffmpeg.py` (`layout_filter`) |
| Add an API endpoint | `server/app.py` |
| Move a data folder | `paths.py`, or set `REELCUT_CLIPS_DIR` / `REELCUT_MUSIC_DIR` / `REELCUT_SFX_DIR` |
