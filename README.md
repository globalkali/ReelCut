# ReelCut

Turn one long video into short, vertical clips with word-by-word captions, ready for TikTok, Reels and Shorts.

```
long video → transcript → best moments → 9:16 reframe → silences removed → captions burned in
```

Cutting, reframing and captioning run on your own computer. Speech is transcribed by a cloud API (Deepgram, ElevenLabs or Groq): only the audio track is sent, as a small compressed MP3, never the video.

![Project page: the best moments picked from a podcast episode, reframed to 9:16 with captions](docs/screenshots/project.jpg)

![Clip editor: live caption preview and caption style gallery](docs/screenshots/editor.jpg)

## Features

- **Finds the best moments.** Scores every passage for hooks, clean starts and finished endings. Can also use Gemini for a second opinion.
- **Smart reframing.** Follows whoever is talking, or stacks two speakers in a split screen.
- **Tight edits.** Removes dead air with Auto-Editor.
- **Animated captions.** Highlights each word as it is spoken. Choose FFmpeg (fast) or Remotion (animated).
- **Local dashboard.** Lets you review, trim, re-caption and download clips in your browser.
- **Background music.** Adds music that ducks automatically under speech.
- **Start from a link.** Paste a YouTube link (or one from any site yt-dlp supports) instead of choosing a file.

## Requirements

- Python 3.12
- [FFmpeg](https://ffmpeg.org/download.html) on your `PATH`
- Node.js 18+ (for the dashboard, Remotion captions and YouTube links)
- A [Deepgram](https://deepgram.com), [ElevenLabs](https://elevenlabs.io) or [Groq](https://groq.com) API key for transcription

## Installation

```bash
git clone https://github.com/globalkali/ReelCut.git
cd ReelCut
python -m venv .venv
```

> Installing gives you two commands: `reelcut` (command line) and `reelcut-dashboard` (web dashboard). `python -m reelcut` and `python -m reelcut.server` do the same.

Activate the environment:

```bash
# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

Install the dependencies:

```bash
pip install -r requirements.txt
```

Then add your transcription API key (see [API keys](#api-keys)).

## Usage

### Command line

```bash
reelcut "path/to/video.mp4"
```

This creates 7 clips (1080×1920, 20–60 s) in `clips/<video name>/`.

```bash
# 10 clips, at most 35 seconds each
reelcut "video.mp4" --clips 10 --max 35

# Keep the whole picture over a blurred background
reelcut "video.mp4" --layout blur

# Animated captions (run `npm install` in reelcut/captions/remotion/ first)
reelcut "video.mp4" --renderer remotion
```

Run `reelcut --help` to see every option.

### Dashboard

Build the web UI once:

```bash
cd web
npm install
npm run build
cd ..
```

Start the server:

```bash
reelcut-dashboard
```

Then open **http://127.0.0.1:8000**. On Windows you can also double-click `start-dashboard.bat`.

To start from a video online, click **New video → From a link** and paste the link. The video is downloaded into the project folder at up to 1080p when the job starts, and the download shows as the first step of the job. If YouTube links stop working, update the downloader with `pip install -U "yt-dlp[default]"`; YouTube changes often.

## API keys

Transcription needs one key from Deepgram, ElevenLabs **or** Groq; Gemini is optional. Enter them in the dashboard's settings (gear icon), or set them as environment variables:

| Variable | Used for | Needed |
|---|---|---|
| `DEEPGRAM_API_KEY` | Transcription (Deepgram Nova) | one of these three |
| `ELEVENLABS_API_KEY` | Transcription (ElevenLabs Scribe) | one of these three |
| `GROQ_API_KEY` | Transcription (Whisper on Groq) | one of these three |
| `GEMINI_API_KEY` | AI ranking of clip candidates | optional |

Pick the default provider in the dashboard's settings. If it has no key, ReelCut uses the first provider that has one.

Keys typed into the dashboard are saved in `clips/settings.json`, which is ignored by git. Never commit that file.

## Music and sound effects

Put your own music in `library/music/` and sound effects in `library/sfx/<category>/`. Git ignores this folder, so your files are never published. Two built-in sounds (a whoosh and a pop) are used when a category is empty. See [library/README.md](library/README.md).

## Project structure

```
ReelCut/
├── reelcut/                  Python package (all the app code)
│   ├── cli.py                command line entry point
│   ├── pipeline.py           the clipping steps, shared by CLI and dashboard
│   ├── paths.py              every file and folder location, in one place
│   ├── config.py             settings and API keys
│   ├── models.py             shared data types (Word, Clip, ...)
│   ├── quality.py            automatic checks on a finished clip
│   ├── media/                FFmpeg commands, link downloads, scene cuts, silence removal, loudness
│   ├── speech/               transcription (Deepgram / ElevenLabs / Groq) and word timing
│   ├── selection/            choosing the best moments (rules + optional Gemini)
│   ├── framing/              face tracking, speaker detection, 9:16 shot planning, punch-in zooms
│   ├── captions/             ASS captions for FFmpeg, and the Remotion animated renderer
│   │   └── remotion/         the Remotion (Node) project
│   ├── audio/                music, sound-effect library and the final mix
│   ├── server/               dashboard backend: API, job queue, worker, project storage
│   └── assets/               fonts, built-in sounds, face-detection model
├── web/                      dashboard frontend (React + Vite)
├── tests/                    test suite (pytest)
├── scripts/                  maintenance scripts (font download)
├── docs/                     usage guide and architecture notes
├── library/                  your music and sound effects (not in git)
└── clips/                    your projects, renders and settings (not in git)
```

How the pieces fit together, and where to start when changing or debugging something: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Running tests

```bash
python -m pytest -q
```

## Documentation

For all options, layouts, timings and how clips are scored, see [docs/USAGE.md](docs/USAGE.md).

## Built with

[PySceneDetect](https://github.com/Breakthrough/PySceneDetect) · [Auto-Editor](https://github.com/WyattBlue/auto-editor) · [FFmpeg](https://ffmpeg.org) · [OpenCV](https://opencv.org) (YuNet face detection) · [yt-dlp](https://github.com/yt-dlp/yt-dlp) · [Remotion](https://github.com/remotion-dev/remotion)

The caption fonts in `reelcut/assets/fonts/` come from [Google Fonts](https://fonts.google.com) and are free to use and share under the [SIL Open Font License](https://openfontlicense.org) or the Apache License 2.0.

> Remotion is free for individuals and companies of up to 3 people. See the [Remotion license](https://remotion.dev/license).

## License

[MIT](LICENSE)

## Disclaimer

Only clip videos and use music you have the rights to publish.
