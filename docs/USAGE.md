# ReelCut usage

Turn one long video into a week of short vertical clips with word-by-word captions.

```
long video  ->  transcript  ->  best moments  ->  cut to 9:16  ->  silences removed  ->  captions burned in
```

## The tools it is built on

| Step | Tool | Repo |
|---|---|---|
| Speech to timed words | Deepgram, ElevenLabs or Groq (cloud API) | https://deepgram.com · https://elevenlabs.io · https://groq.com |
| Face tracking | OpenCV (YuNet) | https://github.com/opencv/opencv |
| Downloading from a link | yt-dlp | https://github.com/yt-dlp/yt-dlp |
| Scene cuts (clean clip edges) | PySceneDetect | https://github.com/Breakthrough/PySceneDetect |
| Silence removal | Auto-Editor | https://github.com/WyattBlue/auto-editor |
| Animated captions (optional renderer) | Remotion | https://github.com/remotion-dev/remotion |
| Cutting, reframing, encoding, default captions | FFmpeg | https://github.com/FFmpeg/FFmpeg |

Picking the moments is done by scoring rules in [reelcut/selection/picker.py](../reelcut/selection/picker.py), not by any of these tools.

## Setup (once)

You need Python 3.12 and FFmpeg on your PATH. In this folder, in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Transcription needs a Deepgram, ElevenLabs or Groq API key. Set `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY` or `GROQ_API_KEY`, or enter the key in the dashboard's settings. Only the audio track is sent, as a compressed MP3.

## Use

```powershell
.\.venv\Scripts\reelcut "D:\videos\my podcast.mp4"
```

That makes 7 clips of 20 to 60 seconds in `clips\my podcast\`:

- `clip_01.mp4` ... `clip_07.mp4`: 1080x1920, ready to post
- `clips.json`: where each clip came from, its score and its text (useful for writing titles)
- `transcript.json`: the saved transcript, so a second run on the same video does not transcribe again

### Options

| Option | What it does | Default |
|---|---|---|
| `--clips N` | How many clips | 7 |
| `--min S` / `--max S` | Shortest / longest clip, seconds | 20 / 60 |
| `--language CODE` | Spoken language, e.g. `en`, `hi`, `ur` | detected |
| `--layout auto` | Smart or split screen, chosen per clip (split for rapid two-person back-and-forth) | yes |
| `--layout smart` | Per-shot crop that follows whoever is talking (or the main face / subject) | |
| `--layout split` | Two speakers stacked top and bottom (portrait outputs) | |
| `--layout crop` | Fill the frame with a fixed centre crop | |
| `--layout blur` | Keep the whole picture, over a blurred copy of itself | |
| `--punch-in subtle\|strong` | Quick zoom on loud emphasis moments, held to the end of the sentence | `off` |
| `--no-tighten` | Keep the silences (skip Auto-Editor) | |
| `--highlight RRGGBB` | Colour of the word being spoken | `FFE500` |
| `--font NAME` | Caption font | Arial Black |
| `--renderer remotion` | Animated captions (see below) | `ffmpeg` |
| `--out DIR` | Output folder | `clips\<video name>` |
| `--keep-work` | Keep intermediate files | |

Examples:

```powershell
# 10 short clips from a gameplay video, whole picture visible
.\.venv\Scripts\reelcut "gameplay.mp4" --clips 10 --max 35 --layout blur
```

## How long it takes

Measured on a 4-core i5-6500 with no usable graphics card:

| Step | Time |
|---|---|
| Transcribing (cloud API) | usually under a minute, even for an hour of video |
| Each clip (cut, silence removal, captions) | 40 to 80 seconds |
| Each clip with `--renderer remotion` | about 6 minutes on the first run, which included a one-time browser download |

A second run on the same video reuses the saved transcript.

## How it picks clips

Every run of sentences between `--min` and `--max` seconds is scored, and the best ones that do not overlap are kept. A clip scores higher when it:

- opens with a question, a number, or a hook phrase ("the truth", "biggest mistake", "nobody", ...)
- starts after a pause and does not start mid-thought ("and", "but", "so", ...)
- ends on a finished sentence followed by a pause (the longer the pause, the better: a topic change beats a breath)
- does not end on a question that is left unanswered
- has fast, dense speech and some questions or exclamations

The rules and their weights are named constants at the top of [reelcut/selection/picker.py](../reelcut/selection/picker.py). Change them there.

## Animated captions with Remotion (optional)

The default captions are drawn by FFmpeg: fast, and no extra install. The Remotion renderer adds a pop-in animation on each caption. It is much slower, because it renders every frame in a headless browser.

```powershell
cd reelcut\captions\remotion
npm install
cd ..\..\..
.\.venv\Scripts\reelcut "talk.mp4" --renderer remotion
```

Remotion is free for individuals and for companies of up to 3 people. Larger companies need a paid licence: https://remotion.dev/license

## Limits

- It clips speech. A video with no talking gives no clips.
- Reframing tracks faces and subjects per shot (`--layout smart`, the default); use `--layout crop` for a fixed centre crop or `--layout blur` to keep the full widescreen frame.
- Video work runs on the processor. Cutting and captioning each clip is the slow step.
- Clips are chosen by scoring rules (plus a second opinion from Gemini if you add a key), not by watching the video. Expect to throw some away.
- Transcription needs an internet connection and a Deepgram, ElevenLabs or Groq API key.
- Disk use: about 0.3 GB for the Python environment, 0.3 GB for Remotion if you install it.

## Local Dashboard (Web UI)

Run the local dashboard on this PC. It only listens on `127.0.0.1`, so other devices cannot reach it:

```powershell
.\.venv\Scripts\reelcut-dashboard
```

Or double-click [start-dashboard.bat](../start-dashboard.bat). Then open `http://127.0.0.1:8000` in your browser to add videos from your PC or from a YouTube link, start and cancel jobs with live progress, review clips (Keep/Reject/Download), edit clip trim & captions with instant live preview and single-clip re-rendering, search the transcript to create clips by hand, swap in runner-up moments, and manage disk usage.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
