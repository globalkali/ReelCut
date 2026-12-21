"""Project storage backed by one `project.json` per video folder under `clips/`."""

import json
import os
import re
import shutil
import string
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from reelcut.media.ffmpeg import has_audio, probe_duration
from reelcut.models import Word
from reelcut.pipeline import load_any_transcript, make_thumbnail
from reelcut.speech.timing import clean_words, words_in_range

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".mov", ".webm", ".avi", ".m4v", ".ts", ".flv"}

DEFAULT_SETTINGS = {
    "clips": 7,
    "min": 20,
    "max": 60,
    "layout": "auto",
    "punch_in": "off",
    "model": "base",
    "language": None,
    "tighten": True,
    "renderer": "auto",
    "font": "Arial Black",
    "highlight": "FFE500",
    "font_size": 88,
    "music": "none",     # none | auto | a file name in the music folder
    "sfx": False,        # whoosh / pop on emphasis moments
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sanitize_id(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip().strip(".")
    return cleaned or "video"


def unique_project_id(clips_root: Path, desired: str) -> str:
    base = sanitize_id(desired)
    candidate = base
    n = 2
    while (clips_root / candidate).exists():
        candidate = f"{base}_{n}"
        n += 1
    return candidate


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def dir_size_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for root, _, files in os.walk(path):
        for fname in files:
            try:
                total += (Path(root) / fname).stat().st_size
            except OSError:
                pass
    return total


def _first_sentence(text: str, limit: int = 80) -> str:
    s = text.strip()
    for sep in ("?", "!", "."):
        idx = s.find(sep)
        if 0 < idx < limit:
            return s[: idx + 1]
    return (s[:limit].rstrip() + "...") if len(s) > limit else s


def _ensure_thumbnail(project_dir: Path, source_path: str | None, clips: list[dict]) -> str | None:
    thumb = project_dir / "thumb.jpg"
    if thumb.is_file():
        return "thumb.jpg"
    candidates: list[Path] = []
    if source_path:
        sp = Path(source_path)
        if sp.is_file():
            candidates.append(sp)
    for c in clips:
        f = project_dir / c.get("file", "")
        if f.is_file():
            candidates.append(f)
            break
    for media in candidates:
        if make_thumbnail(media, thumb):
            return "thumb.jpg"
    return None


def _ensure_clip_thumb(project_dir: Path, clip: dict) -> str | None:
    rel = clip.get("thumbnail")
    if rel and (project_dir / rel).is_file():
        return rel
    mp4 = project_dir / clip.get("file", "")
    if not mp4.is_file():
        return None
    target_rel = f"thumbs/{mp4.stem}.jpg"
    if make_thumbnail(mp4, project_dir / target_rel, at_seconds=1.5, width=360):
        return target_rel
    return None


def _migrate_legacy_folder(project_dir: Path) -> dict | None:
    """Import an existing CLI output folder (`clips.json` / `transcript.json`) as a project."""
    clips_json = project_dir / "clips.json"
    transcript_json = project_dir / "transcript.json"
    mp4s = sorted(project_dir.glob("clip_*.mp4"))
    if not clips_json.is_file() and not transcript_json.is_file() and not mp4s:
        return None

    raw_clips: list[dict] = []
    if clips_json.is_file():
        try:
            raw_clips = json.loads(clips_json.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw_clips = []

    language = None
    word_count = 0
    transcript_words: list[Word] = []
    if transcript_json.is_file():
        loaded = load_any_transcript(transcript_json)
        if loaded:
            language, raw_words = loaded
            transcript_words = clean_words(raw_words)
            word_count = len(transcript_words)

    clips: list[dict] = []
    max_end = 0.0
    for idx, item in enumerate(raw_clips, 1):
        fname = item.get("file", f"clip_{idx:02d}.mp4")
        start_val = float(item.get("start", 0.0))
        end_val = float(item.get("end", 0.0))
        max_end = max(max_end, end_val)
        cwords = (
            [
                [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
                for w in words_in_range(transcript_words, start_val, end_val)
            ]
            if transcript_words
            else []
        )
        entry = {
            "id": idx,
            "file": fname,
            "base_file": None,
            "thumbnail": None,
            "start": start_val,
            "end": end_val,
            "duration": float(item.get("duration", 0.0)),
            "score": float(item.get("score", 0.0)),
            "text": item.get("text", ""),
            "words": cwords,
            "tightened": False,
            "layout": "crop",
            "style": {
                "font": DEFAULT_SETTINGS["font"],
                "highlight": DEFAULT_SETTINGS["highlight"],
                "font_size": DEFAULT_SETTINGS["font_size"],
            },
            "status": "new",
            "title": _first_sentence(item.get("text", "")),
            "description": "",
            "hashtags": [],
            "planned_day": None,
            "posted": False,
        }
        entry["thumbnail"] = _ensure_clip_thumb(project_dir, entry)
        clips.append(entry)

    # Check if a matching file exists inside `test media/` for convenience.
    source_path = None
    test_media = project_dir.parent.parent / "test media"
    if test_media.is_dir():
        for candidate in test_media.iterdir():
            if candidate.is_file() and candidate.stem == project_dir.name:
                source_path = str(candidate.resolve())
                break

    duration = 0.0
    if source_path:
        try:
            duration = round(probe_duration(Path(source_path)), 2)
        except Exception:
            duration = round(max_end, 2)
    else:
        duration = round(max_end, 2)

    thumb = _ensure_thumbnail(project_dir, source_path, clips)
    project = {
        "id": project_dir.name,
        "name": project_dir.name,
        "source_path": source_path,
        "duration": duration,
        "status": "ready" if clips else "new",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "settings": dict(DEFAULT_SETTINGS),
        "thumbnail": thumb,
        "language": language,
        "word_count": word_count,
        "error": None,
        "clips": clips,
        "candidates": [],
    }
    _write_json_atomic(project_dir / "project.json", project)
    return project


def load_project(clips_root: Path, project_id: str) -> dict | None:
    project_dir = clips_root / project_id
    if not project_dir.is_dir():
        return None
    pfile = project_dir / "project.json"
    if pfile.is_file():
        try:
            data = json.loads(pfile.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        data["id"] = project_dir.name
        # Fill missing thumbnails lazily (e.g. if project was moved).
        changed = False
        if not data.get("thumbnail") or not (project_dir / str(data["thumbnail"])).is_file():
            thumb = _ensure_thumbnail(project_dir, data.get("source_path"), data.get("clips", []))
            if thumb != data.get("thumbnail"):
                data["thumbnail"] = thumb
                changed = True
        for clip in data.get("clips", []):
            if not clip.get("thumbnail") or not (project_dir / str(clip["thumbnail"])).is_file():
                cthumb = _ensure_clip_thumb(project_dir, clip)
                if cthumb != clip.get("thumbnail"):
                    clip["thumbnail"] = cthumb
                    changed = True
            if not clip.get("words") and (project_dir / "transcript.json").is_file():
                loaded = load_any_transcript(project_dir / "transcript.json")
                if loaded:
                    _, raw_words = loaded
                    cwords = words_in_range(
                        clean_words(raw_words),
                        float(clip.get("start", 0.0)),
                        float(clip.get("end", 0.0)),
                    )
                    if cwords:
                        clip["words"] = [
                            [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
                            for w in cwords
                        ]
                        changed = True
        if changed:
            save_project(clips_root, data)
        return data
    return _migrate_legacy_folder(project_dir)


def save_project(clips_root: Path, project: dict) -> dict:
    project["updated_at"] = _now_iso()
    project_dir = clips_root / project["id"]
    _write_json_atomic(project_dir / "project.json", project)
    return project


def list_projects(clips_root: Path) -> list[dict]:
    if not clips_root.is_dir():
        return []
    projects: list[dict] = []
    for entry in sorted(clips_root.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        proj = load_project(clips_root, entry.name)
        if proj is not None:
            proj["size_bytes"] = dir_size_bytes(entry)
            projects.append(proj)
    projects.sort(key=lambda p: p.get("updated_at", ""), reverse=True)
    return projects


def _merge_settings(settings: dict | None) -> dict:
    merged = dict(DEFAULT_SETTINGS)
    for k, v in (settings or {}).items():
        if k in DEFAULT_SETTINGS and v is not None:
            merged[k] = v
        elif k == "language":
            merged[k] = v or None
    return merged


def create_link_project(clips_root: Path, info: dict, settings: dict | None = None) -> dict:
    """A project for a video that is still to be downloaded from `info["url"]`.

    `source_path` stays empty until the pipeline job has downloaded the video.
    """
    clips_root.mkdir(parents=True, exist_ok=True)
    name = (info.get("title") or "video").strip() or "video"
    # Folder name: no emoji (some tools choke on them) and short enough for Windows paths.
    folder = re.sub(r"[^\u0000-\uffff]", "", name)
    folder = re.sub(r"\s+", " ", folder).strip()[:80].strip() or "video"
    project_id = unique_project_id(clips_root, folder)
    (clips_root / project_id).mkdir(parents=True, exist_ok=True)
    merged = _merge_settings(settings)
    project = {
        "id": project_id,
        "name": name,
        "source_path": None,
        "source_url": info["url"],
        "duration": round(float(info.get("duration") or 0), 2),
        "status": "new",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "settings": merged,
        "thumbnail": None,
        "language": merged.get("language"),
        "word_count": 0,
        "error": None,
        "clips": [],
        "candidates": [],
    }
    save_project(clips_root, project)
    project["size_bytes"] = 0
    return project


def register_video_in_dir(
    clips_root: Path,
    project_id: str,
    display_name: str,
    video_path: Path,
    settings: dict | None = None,
) -> dict:
    """Validate `video_path` and write `project.json` inside `clips_root / project_id`."""
    video = video_path.resolve()
    if not video.is_file():
        raise FileNotFoundError(f"Video file not found: {video}")
    if not has_audio(video):
        raise ValueError("This video has no audio track, so there is no speech to clip from.")
    duration = round(probe_duration(video), 2)

    project_dir = clips_root / project_id
    project_dir.mkdir(parents=True, exist_ok=True)

    merged_settings = _merge_settings(settings)
    thumb = make_thumbnail(video, project_dir / "thumb.jpg")
    project = {
        "id": project_id,
        "name": display_name,
        "source_path": str(video),
        "duration": duration,
        "status": "new",
        "created_at": _now_iso(),
        "updated_at": _now_iso(),
        "settings": merged_settings,
        "thumbnail": "thumb.jpg" if thumb else None,
        "language": merged_settings.get("language"),
        "word_count": 0,
        "error": None,
        "clips": [],
        "candidates": [],
    }
    save_project(clips_root, project)
    project["size_bytes"] = dir_size_bytes(project_dir)
    return project


def create_project(
    clips_root: Path,
    source_path: str,
    settings: dict | None = None,
    name: str | None = None,
) -> dict:
    video = Path(source_path).expanduser().resolve()
    if not video.is_file():
        raise FileNotFoundError(f"Video file not found: {video}")
    if not has_audio(video):
        raise ValueError("This video has no audio track, so there is no speech to clip from.")

    clips_root.mkdir(parents=True, exist_ok=True)
    desired_name = (name or video.stem).strip() or video.stem
    project_id = unique_project_id(clips_root, desired_name)
    return register_video_in_dir(clips_root, project_id, desired_name, video, settings)


def update_clip(clips_root: Path, project_id: str, clip_id: int, patch: dict) -> dict | None:
    project = load_project(clips_root, project_id)
    if project is None:
        return None
    allowed = {
        "status",
        "title",
        "description",
        "hashtags",
        "planned_day",
        "posted",
        "start",
        "end",
        "words",
        "text",
        "style",
        "layout",
        "punch_in",
        "tightened",
        "orientation",
        "music",
        "sfx",
    }
    for clip in project.get("clips", []):
        if clip.get("id") == clip_id:
            for k, v in patch.items():
                if k in allowed:
                    clip[k] = v
            if "words" in patch and "text" not in patch and isinstance(clip.get("words"), list):
                clip["text"] = " ".join(str(w[0]) for w in clip["words"] if w and str(w[0]).strip())
            save_project(clips_root, project)
            return clip
    return None


def load_project_transcript(clips_root: Path, project_id: str) -> dict | None:
    project_dir = clips_root / project_id
    tfile = project_dir / "transcript.json"
    if not tfile.is_file():
        return None
    loaded = load_any_transcript(tfile)
    if loaded is None:
        return None
    language, raw_words = loaded
    words = clean_words(raw_words)
    return {
        "language": language,
        "words": [
            [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
            for w in words
        ],
    }


def add_manual_clip(
    clips_root: Path,
    project_id: str,
    start: float,
    end: float,
    text: str | None = None,
    score: float = 0.0,
    layout: str | None = None,
    tighten: bool | None = None,
    style: dict | None = None,
) -> dict | None:
    project = load_project(clips_root, project_id)
    if project is None:
        return None
    if end <= start:
        raise ValueError("Clip end must be after start.")

    existing_ids = [int(c.get("id", 0)) for c in project.get("clips", [])]
    clip_id = max(existing_ids, default=0) + 1
    fname = f"clip_{clip_id:02d}.mp4"

    transcript = load_project_transcript(clips_root, project_id)
    clip_words: list[list] = []
    if transcript:
        all_words = [Word(w[0], w[1], w[2], w[3] if len(w) > 3 else None) for w in transcript["words"]]
        clip_words = [
            [w.text, w.start, w.end, w.speaker] if w.speaker is not None else [w.text, w.start, w.end]
            for w in words_in_range(all_words, start, end)
        ]

    clip_text = (text or "").strip() or " ".join(w[0] for w in clip_words)
    cfg = project.get("settings") or DEFAULT_SETTINGS
    clip_style = {
        "font": (style or {}).get("font") or cfg.get("font", DEFAULT_SETTINGS["font"]),
        "highlight": (style or {}).get("highlight") or cfg.get("highlight", DEFAULT_SETTINGS["highlight"]),
        "font_size": int((style or {}).get("font_size") or cfg.get("font_size", DEFAULT_SETTINGS["font_size"])),
    }

    entry = {
        "id": clip_id,
        "file": fname,
        "base_file": None,
        "thumbnail": None,
        "start": round(float(start), 2),
        "end": round(float(end), 2),
        "duration": round(float(end - start), 2),
        "score": round(float(score), 3),
        "text": clip_text,
        "words": clip_words,
        "tightened": bool(cfg.get("tighten", True) if tighten is None else tighten),
        "layout": layout or cfg.get("layout", DEFAULT_SETTINGS["layout"]),
        "style": clip_style,
        "status": "new",
        "title": _first_sentence(clip_text) or f"Clip {clip_id}",
        "description": "",
        "hashtags": [],
        "planned_day": None,
        "posted": False,
        "rendered_at": None,
    }
    project.setdefault("clips", []).append(entry)
    # Remove matching runner-up candidate if this clip came from "Other candidates".
    project["candidates"] = [
        c for c in project.get("candidates", [])
        if not (abs(float(c.get("start", -1)) - start) < 0.5 and abs(float(c.get("end", -1)) - end) < 0.5)
    ]
    save_project(clips_root, project)
    return entry


def delete_clip(clips_root: Path, project_id: str, clip_id: int) -> bool:
    project = load_project(clips_root, project_id)
    if project is None:
        return False
    project_dir = clips_root / project_id
    kept = []
    removed = None
    for clip in project.get("clips", []):
        if clip.get("id") == clip_id:
            removed = clip
        else:
            kept.append(clip)
    if removed is None:
        return False
    project["clips"] = kept
    for rel_key in ("file", "base_file", "thumbnail"):
        rel = removed.get(rel_key)
        if rel:
            try:
                (project_dir / rel).unlink(missing_ok=True)
            except OSError:
                pass
    save_project(clips_root, project)
    return True


def delete_project(clips_root: Path, project_id: str) -> bool:
    project_dir = clips_root / project_id
    if not project_dir.is_dir():
        return False
    shutil.rmtree(project_dir)
    return True


def storage_info(clips_root: Path) -> dict:
    clips_root.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(clips_root)
    per_project = []
    total_work = 0
    total_clips = 0
    for entry in sorted(clips_root.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        size = dir_size_bytes(entry)
        work_size = dir_size_bytes(entry / "_clipper_work")
        base_size = dir_size_bytes(entry / "base")
        total_clips += size
        total_work += work_size
        per_project.append({
            "id": entry.name,
            "size_bytes": size,
            "work_bytes": work_size,
            "base_bytes": base_size,
        })
    per_project.sort(key=lambda item: item["size_bytes"], reverse=True)
    return {
        "drive": str(clips_root.resolve().anchor),
        "free_bytes": usage.free,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "clips_bytes": total_clips,
        "work_bytes": total_work,
        "low_space": usage.free < 2 * 1024 ** 3,
        "projects": per_project,
    }


def cleanup_storage(clips_root: Path, project_id: str | None = None, include_base: bool = False) -> dict:
    freed = 0
    targets = [clips_root / project_id] if project_id else list(clips_root.iterdir())
    for entry in targets:
        if not entry.is_dir():
            continue
        for sub in (["_clipper_work", "base"] if include_base else ["_clipper_work"]):
            folder = entry / sub
            if folder.is_dir():
                freed += dir_size_bytes(folder)
                shutil.rmtree(folder, ignore_errors=True)
    return {"freed_bytes": freed, "storage": storage_info(clips_root)}


def browse_path(path_str: str | None = None) -> dict:
    """List folders and video files on this PC for the New Video picker."""
    if not path_str or not path_str.strip():
        if os.name == "nt":
            drives = []
            for letter in string.ascii_uppercase:
                root = Path(f"{letter}:\\")
                if root.exists():
                    drives.append({
                        "name": f"{letter}:\\",
                        "path": str(root),
                        "kind": "drive",
                        "size_bytes": 0,
                    })
            return {"current": "", "parent": None, "entries": drives}
        target = Path.home()
    else:
        target = Path(path_str).expanduser()
        if target.is_file():
            target = target.parent
        if not target.exists():
            raise FileNotFoundError(f"Folder not found: {target}")

    target = target.resolve()
    parent: str | None = None
    if target.parent != target:
        parent = str(target.parent)
    elif os.name == "nt":
        parent = ""  # back to drive list

    dirs = []
    videos = []
    try:
        for item in target.iterdir():
            if item.name.startswith(".") or item.name.startswith("$"):
                continue
            try:
                if item.is_dir():
                    dirs.append({
                        "name": item.name,
                        "path": str(item),
                        "kind": "dir",
                        "size_bytes": 0,
                    })
                elif item.is_file() and item.suffix.lower() in VIDEO_EXTENSIONS:
                    videos.append({
                        "name": item.name,
                        "path": str(item),
                        "kind": "video",
                        "size_bytes": item.stat().st_size,
                    })
            except OSError:
                continue
    except PermissionError as err:
        raise PermissionError(f"Cannot read folder: {target}") from err

    dirs.sort(key=lambda e: e["name"].lower())
    videos.sort(key=lambda e: e["name"].lower())
    return {
        "current": str(target),
        "parent": parent,
        "entries": dirs + videos,
    }


def _is_hidden_windows_desktop() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        class STARTUPINFOW(ctypes.Structure):
            _fields_ = [
                ("cb", wt.DWORD), ("lpReserved", wt.LPWSTR), ("lpDesktop", wt.LPWSTR),
                ("lpTitle", wt.LPWSTR), ("dwX", wt.DWORD), ("dwY", wt.DWORD),
                ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD), ("dwXCountChars", wt.DWORD),
                ("dwYCountChars", wt.DWORD), ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
                ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE),
            ]

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        ctypes.windll.kernel32.GetStartupInfoW(ctypes.byref(si))
        desk = (si.lpDesktop or "").lower()
        return bool(desk) and desk not in ("winsta0\\default", "default")
    except Exception:
        return False


def pick_video_file(initial_path: str | None = None) -> str | None:
    """Open the native Windows/OS Explorer file picker and return the chosen video path."""
    if _is_hidden_windows_desktop():
        raise RuntimeError(
            "Server is running on a background desktop session; use file upload or start via start-dashboard.bat."
        )

    init_dir = ""
    if initial_path and initial_path.strip():
        p = Path(initial_path.strip()).expanduser()
        if p.is_file():
            init_dir = str(p.parent)
        elif p.is_dir():
            init_dir = str(p)

    script = (
        "import sys, tkinter as tk\n"
        "from tkinter import filedialog\n"
        "sys.stdout.reconfigure(encoding='utf-8')\n"
        "root = tk.Tk()\n"
        "root.withdraw()\n"
        "root.attributes('-topmost', True)\n"
        "init_dir = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None\n"
        "path = filedialog.askopenfilename(\n"
        "    title='Select a video file',\n"
        "    initialdir=init_dir,\n"
        "    filetypes=[\n"
        "        ('Video files', '*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.ts *.flv'),\n"
        "        ('All files', '*.*'),\n"
        "    ],\n"
        ")\n"
        "root.destroy()\n"
        "print(path or '')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script, init_dir],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "Could not open file picker dialog")
    chosen = result.stdout.strip()
    return str(Path(chosen)) if chosen else None
