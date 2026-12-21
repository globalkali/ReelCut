"""Fetch a video from a link (YouTube and the other sites yt-dlp supports).

`link_info` reads the title and length without downloading, so the dashboard
can name the project and reject bad links straight away. `download_video`
saves the video as `source.mp4` in the project folder; the pipeline job calls
it, so the download shows up as a normal job stage with progress and Cancel.
"""

import re
import shutil
from pathlib import Path
from urllib.parse import urlparse

MAX_HEIGHT = 1080  # the vertical output is 1080x1920, more is wasted disk
# H.264 + AAC first: OpenCV (face tracking) and every browser can read it;
# YouTube's AV1/VP9 streams are only a fallback.
FORMAT = (
    f"bv[height<={MAX_HEIGHT}][vcodec^=avc1]+ba[ext=m4a]"
    f"/bv[height<={MAX_HEIGHT}][vcodec^=avc1]+ba"
    f"/bv*[height<={MAX_HEIGHT}]+ba"
    f"/b[height<={MAX_HEIGHT}]/b"
)


class LinkError(ValueError):
    """The link can't be used (not a link, unsupported, private, live...)."""


def is_link(text: str | None) -> bool:
    try:
        parsed = urlparse((text or "").strip())
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


class _QuietLogger:
    """yt-dlp still prints errors in quiet mode; they reach the user as LinkError instead."""

    def debug(self, msg):
        pass

    info = warning = error = debug


def _options(**extra) -> dict:
    opts = {
        "logger": _QuietLogger(),
        "socket_timeout": 30,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,          # a watch link inside a playlist means just that video
        "format": FORMAT,
        "merge_output_format": "mp4",
        "retries": 5,
        "fragment_retries": 5,
    }
    # YouTube needs a JavaScript runtime; Node is already installed for Remotion.
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
    opts.update(extra)
    return opts


def _clean_error(err: Exception) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(err))
    text = text.replace("ERROR: ", "").strip()
    return text.splitlines()[0][:300] if text else "The link could not be read."


def link_info(url: str) -> dict:
    """Title, duration and approximate size of the video behind `url`."""
    if not is_link(url):
        raise LinkError("Paste a full link that starts with http:// or https://")
    import yt_dlp

    try:
        # extract_flat: a playlist link is reported as a playlist straight away
        # instead of yt-dlp reading every video in it first.
        with yt_dlp.YoutubeDL(_options(skip_download=True, extract_flat="in_playlist")) as ydl:
            info = ydl.extract_info(url.strip(), download=False)
    except Exception as err:  # yt-dlp raises DownloadError / ExtractorError subclasses
        raise LinkError(_clean_error(err)) from err
    if not info:
        raise LinkError("No video found at that link.")
    if info.get("_type") == "playlist":
        raise LinkError("That is a playlist link. Paste the link of a single video.")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise LinkError("Live streams can't be clipped until they have finished.")

    size = info.get("filesize") or info.get("filesize_approx")
    if not size:
        size = sum(
            (f.get("filesize") or f.get("filesize_approx") or 0)
            for f in info.get("requested_formats") or []
        ) or None
    return {
        "url": info.get("webpage_url") or url.strip(),
        "title": (info.get("title") or "video").strip(),
        "duration": float(info.get("duration") or 0),
        "size_bytes": int(size) if size else None,
        "uploader": info.get("uploader") or info.get("channel"),
    }


def download_video(url: str, dest_dir: Path, on_progress=None) -> Path:
    """Download `url` into `dest_dir/source.mp4` and return its path.

    `on_progress(fraction, message)` is called as bytes arrive. A cancelled
    download leaves `.part` files that the next run resumes from.
    """
    import yt_dlp

    dest_dir.mkdir(parents=True, exist_ok=True)
    # YouTube sends video and audio as separate files; weight each part by its
    # size so one progress bar covers the whole download.
    state = {"weights": {}, "done": set(), "last": -1.0}

    def report(frac: float, message: str) -> None:
        if on_progress is not None and (frac - state["last"] >= 0.01 or frac >= 1.0):
            state["last"] = frac
            on_progress(frac, message)

    def hook(d: dict) -> None:
        fid = (d.get("info_dict") or {}).get("format_id")
        weights = state["weights"]
        weight = weights.get(fid, 1.0 / max(1, len(weights)))
        before = sum(weights.get(f, 0.0) for f in state["done"] if f != fid)
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            part = min(1.0, (d.get("downloaded_bytes") or 0) / total) if total else 0.0
            frac = min(1.0, before + weight * part)
            speed = d.get("speed")
            rate = f" at {speed / 1024 / 1024:.1f} MB/s" if speed else ""
            report(frac, f"Downloading video {frac * 100:.0f}%{rate}...")
        elif d.get("status") == "finished":
            state["done"].add(fid)
            frac = min(1.0, before + weight)
            if frac >= 0.999:
                report(1.0, "Download finished, joining video and audio...")
            else:
                report(frac, f"Downloading video {frac * 100:.0f}%...")

    opts = _options(
        outtmpl={"default": str(dest_dir / "source.%(ext)s")},
        progress_hooks=[hook],
        continuedl=True,
        overwrites=False,
    )
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            parts = (info or {}).get("requested_formats") or [info or {}]
            sizes = [p.get("filesize") or p.get("filesize_approx") or 0 for p in parts]
            grand = sum(sizes)
            state["weights"] = {
                p.get("format_id"): (size / grand if grand else 1.0 / len(parts))
                for p, size in zip(parts, sizes)
            }
            info = ydl.process_ie_result(info, download=True)
    except Exception as err:
        raise RuntimeError(f"Download failed: {_clean_error(err)}") from err

    candidates = []
    if info:
        for item in info.get("requested_downloads") or []:
            if item.get("filepath"):
                candidates.append(Path(item["filepath"]))
        if info.get("filepath"):
            candidates.append(Path(info["filepath"]))
    candidates.append(dest_dir / "source.mp4")
    candidates += sorted(p for p in dest_dir.glob("source.*") if p.suffix not in (".part", ".ytdl"))
    for path in candidates:
        if path.is_file() and path.stat().st_size > 0:
            return path
    raise RuntimeError("Download finished but the video file was not found.")
