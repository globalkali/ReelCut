"""Local FastAPI server for the ReelCut dashboard (`python -m reelcut.server`).

Listens strictly on 127.0.0.1:8000 (this PC only). Serves API endpoints,
range-seekable media files, SSE live progress streams, and the built React UI.
"""

import asyncio
import json
import os
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from reelcut.config import detect_key_provider, get_public_settings, save_settings, test_api_key
from reelcut.media.download import LinkError, link_info
from reelcut.server.jobs import JobManager
from reelcut.server.projects import (
    VIDEO_EXTENSIONS,
    add_manual_clip,
    browse_path,
    cleanup_storage,
    create_link_project,
    create_project,
    delete_clip,
    delete_project,
    list_projects,
    load_project,
    load_project_transcript,
    pick_video_file,
    register_video_in_dir,
    storage_info,
    unique_project_id,
    update_clip,
)

from reelcut.paths import CLIPS_DIR as DEFAULT_CLIPS_ROOT
from reelcut.paths import FONTS_DIR, WEB_DIST


def _open_in_explorer(folder: Path) -> None:
    try:
        if os.name == "nt":
            os.startfile(str(folder))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except OSError as err:
        raise HTTPException(status_code=500, detail=str(err)) from err


class CreateProjectBody(BaseModel):
    source_path: str = Field(..., min_length=1)
    name: str | None = None
    settings: dict | None = None
    auto_start: bool = False


class LinkBody(BaseModel):
    url: str = Field(..., min_length=1)


class LinkProjectBody(BaseModel):
    url: str = Field(..., min_length=1)
    settings: dict | None = None
    auto_start: bool = True


class RunJobBody(BaseModel):
    settings: dict | None = None


class ClipPatchBody(BaseModel):
    status: str | None = None
    title: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None
    planned_day: str | None = None
    posted: bool | None = None
    start: float | None = None
    end: float | None = None
    words: list | None = None
    text: str | None = None
    style: dict | None = None
    layout: str | None = None
    punch_in: str | None = None
    tightened: bool | None = None
    orientation: str | None = None
    music: str | None = None
    sfx: bool | None = None


class CreateClipBody(BaseModel):
    start: float
    end: float
    text: str | None = None
    score: float = 0.0
    layout: str | None = None
    tighten: bool | None = None
    style: dict | None = None
    orientation: str | None = None
    auto_render: bool = True


class RenderClipBody(BaseModel):
    recut: bool = False


class CleanupBody(BaseModel):
    project_id: str | None = None
    include_base: bool = False


class PickFileBody(BaseModel):
    initial_path: str | None = None


class SettingsPatchBody(BaseModel):
    transcription_provider: str | None = None
    deepgram_api_key: str | None = None
    elevenlabs_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    deepgram_model: str | None = None
    elevenlabs_model: str | None = None
    groq_model: str | None = None


class DetectKeyBody(BaseModel):
    api_key: str


class TestKeyBody(BaseModel):
    provider: str
    api_key: str


def create_app(
    clips_root: Path = DEFAULT_CLIPS_ROOT,
    web_dist: Path = WEB_DIST,
    runner_cmd=None,
) -> FastAPI:
    clips_root = Path(clips_root).resolve()
    clips_root.mkdir(parents=True, exist_ok=True)
    jobs = JobManager(clips_root, runner_cmd=runner_cmd)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            jobs.shutdown()

    app = FastAPI(title="ReelCut", lifespan=lifespan)
    app.state.clips_root = clips_root
    app.state.jobs = jobs

    # Allow Vite dev server on localhost during UI development.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _enrich(project: dict) -> dict:
        active = jobs.active_for_project(project["id"])
        project["active_job"] = active.to_dict() if active else None
        if active and active.status in ("queued", "running"):
            project["status"] = "working" if active.status == "running" else "queued"
        return project

    def _safe_child(base: Path, *parts: str) -> Path:
        target = (base.joinpath(*parts)).resolve()
        base_resolved = base.resolve()
        if target != base_resolved and base_resolved not in target.parents:
            raise HTTPException(status_code=400, detail="Invalid path")
        return target

    @app.get("/api/projects")
    def api_list_projects():
        return [_enrich(p) for p in list_projects(clips_root)]

    @app.post("/api/projects", status_code=201)
    def api_create_project(body: CreateProjectBody):
        try:
            project = create_project(clips_root, body.source_path, body.settings, body.name)
        except FileNotFoundError as err:
            raise HTTPException(status_code=404, detail=str(err)) from err
        except (ValueError, RuntimeError) as err:
            raise HTTPException(status_code=400, detail=str(err)) from err

        if body.auto_start:
            jobs.enqueue(project["id"], project.get("settings"))
            project = load_project(clips_root, project["id"]) or project
        return _enrich(project)

    @app.post("/api/projects/upload", status_code=201)
    async def api_upload_project(
        request: Request,
        filename: str = Query(..., min_length=1),
        settings: str = Query(default="{}"),
        auto_start: bool = Query(default=False),
    ):
        clean_name = Path(filename).name
        ext = Path(clean_name).suffix.lower()
        if ext not in VIDEO_EXTENSIONS:
            ext = ".mp4"
        display_name = Path(clean_name).stem.strip() or "video"

        try:
            parsed_settings = json.loads(settings) if settings else {}
        except ValueError:
            parsed_settings = {}

        content_len = request.headers.get("content-length")
        if content_len and content_len.isdigit():
            target_dir = clips_root if clips_root.exists() else clips_root.parent
            free = shutil.disk_usage(target_dir).free
            min_buffer = 50 * 1024 * 1024  # 50MB safety reserve
            if int(content_len) > max(0, free - min_buffer):
                raise HTTPException(
                    status_code=400,
                    detail="Not enough free disk space to copy this video. Paste its local file path instead to use it without copying.",
                )

        project_id = unique_project_id(clips_root, display_name)
        project_dir = clips_root / project_id
        project_dir.mkdir(parents=True, exist_ok=True)
        dest = project_dir / f"source{ext}"

        try:
            written = 0
            with dest.open("wb") as fh:
                async for chunk in request.stream():
                    if chunk:
                        fh.write(chunk)
                        written += len(chunk)
            if written == 0:
                raise ValueError("Uploaded file is empty.")
            project = register_video_in_dir(
                clips_root, project_id, display_name, dest, parsed_settings
            )
        except (ValueError, RuntimeError, FileNotFoundError) as err:
            shutil.rmtree(project_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail=str(err)) from err
        except Exception as err:
            shutil.rmtree(project_dir, ignore_errors=True)
            raise HTTPException(status_code=500, detail=str(err)) from err

        if auto_start:
            jobs.enqueue(project["id"], project.get("settings"))
            project = load_project(clips_root, project["id"]) or project
        return _enrich(project)

    def _check_link(url: str) -> dict:
        try:
            info = link_info(url)
        except LinkError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        if info["size_bytes"]:
            target = clips_root if clips_root.exists() else clips_root.parent
            free = shutil.disk_usage(target).free
            info["free_bytes"] = free
            if info["size_bytes"] > max(0, free - 300 * 1024 * 1024):
                raise HTTPException(
                    status_code=400,
                    detail=f"This video is about {info['size_bytes'] / 1024 ** 3:.1f} GB and there is only "
                           f"{free / 1024 ** 3:.1f} GB free. Free some space first.",
                )
        return info

    @app.post("/api/link-info")
    def api_link_info(body: LinkBody):
        return _check_link(body.url)

    @app.post("/api/projects/from-link", status_code=201)
    def api_project_from_link(body: LinkProjectBody):
        info = _check_link(body.url)
        project = create_link_project(clips_root, info, body.settings)
        if body.auto_start:
            jobs.enqueue(project["id"], project.get("settings"))
        else:
            jobs.enqueue(project["id"], {"__job_kind": "download"})
        project = load_project(clips_root, project["id"]) or project
        return _enrich(project)

    @app.get("/api/projects/{project_id}")
    def api_get_project(project_id: str):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return _enrich(project)

    @app.delete("/api/projects/{project_id}")
    def api_delete_project(project_id: str):
        _safe_child(clips_root, project_id)
        active = jobs.active_for_project(project_id)
        if active and active.status in ("queued", "running"):
            raise HTTPException(status_code=409, detail="Cancel the running job before deleting this project.")
        if not delete_project(clips_root, project_id):
            raise HTTPException(status_code=404, detail="Project not found")
        return {"deleted": project_id}

    @app.post("/api/projects/{project_id}/run")
    def api_run_project(project_id: str, body: RunJobBody | None = None):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        has_file = bool(project.get("source_path")) and Path(project["source_path"]).is_file()
        if not has_file and not project.get("source_url"):
            raise HTTPException(
                status_code=400,
                detail="Source video path is missing or moved. Add the video again with its current path.",
            )
        job = jobs.enqueue(project_id, body.settings if body else None)
        return job.to_dict()

    @app.post("/api/projects/{project_id}/open-folder")
    def api_open_folder(project_id: str):
        folder = _safe_child(clips_root, project_id)
        if not folder.is_dir():
            raise HTTPException(status_code=404, detail="Project folder not found")
        _open_in_explorer(folder)
        return {"opened": str(folder)}

    @app.get("/api/music")
    def api_music():
        from reelcut.audio.mix import MUSIC_DIR, list_music

        return {"folder": str(MUSIC_DIR), "tracks": list_music()}

    @app.get("/api/sfx")
    def api_sfx():
        """The sound-effect pack by category, for checking what is installed."""
        from reelcut.audio.sfx import BUNDLED, CATEGORIES, library_summary
        from reelcut.paths import SFX_LIBRARY_DIR

        files = library_summary()
        return {
            "folder": str(SFX_LIBRARY_DIR),
            "categories": [
                {"id": cat, "label": label, "files": files[cat], "built_in": BUNDLED.get(cat)}
                for cat, label in CATEGORIES.items()
            ],
        }

    @app.post("/api/music/open-folder")
    def api_open_music_folder():
        from reelcut.audio.mix import MUSIC_DIR

        MUSIC_DIR.mkdir(parents=True, exist_ok=True)
        _open_in_explorer(MUSIC_DIR)
        return {"opened": str(MUSIC_DIR)}

    @app.get("/api/projects/{project_id}/candidates")
    def api_get_candidates(project_id: str):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        return project.get("candidates", [])

    @app.get("/api/projects/{project_id}/transcript")
    def api_get_transcript(project_id: str):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        data = load_project_transcript(clips_root, project_id)
        if data is None:
            return {"language": project.get("language"), "words": []}
        return data

    @app.get("/api/projects/{project_id}/source")
    def api_serve_source(project_id: str):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        src = project.get("source_path")
        if not src or not Path(src).is_file():
            raise HTTPException(status_code=404, detail="Source video file not found on disk")
        return FileResponse(Path(src))

    @app.post("/api/projects/{project_id}/clips", status_code=201)
    def api_create_clip(project_id: str, body: CreateClipBody):
        _safe_child(clips_root, project_id)
        try:
            clip = add_manual_clip(
                clips_root,
                project_id,
                start=body.start,
                end=body.end,
                text=body.text,
                score=body.score,
                layout=body.layout,
                tighten=body.tighten,
                style=body.style,
            )
        except ValueError as err:
            raise HTTPException(status_code=400, detail=str(err)) from err
        if clip is None:
            raise HTTPException(status_code=404, detail="Project not found")
        job_dict = None
        if body.auto_render:
            job = jobs.enqueue(
                project_id,
                {"__job_kind": "render_clip", "__clip_id": clip["id"], "__recut": True},
                mark_project=False,
            )
            job_dict = job.to_dict()
        return {"clip": clip, "job": job_dict}

    @app.post("/api/projects/{project_id}/clips/{clip_id}/render")
    def api_render_clip(project_id: str, clip_id: int, body: RenderClipBody | None = None):
        _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        clip = next((c for c in project.get("clips", []) if c.get("id") == clip_id), None)
        if clip is None:
            raise HTTPException(status_code=404, detail="Clip not found")
        recut = bool(body.recut) if body else False
        job = jobs.enqueue(
            project_id,
            {"__job_kind": "render_clip", "__clip_id": clip_id, "__recut": recut},
            mark_project=False,
        )
        return job.to_dict()

    @app.delete("/api/projects/{project_id}/clips/{clip_id}")
    def api_delete_clip(project_id: str, clip_id: int):
        _safe_child(clips_root, project_id)
        if not delete_clip(clips_root, project_id, clip_id):
            raise HTTPException(status_code=404, detail="Clip not found")
        return {"deleted": clip_id}

    @app.patch("/api/projects/{project_id}/clips/{clip_id}")
    def api_patch_clip(project_id: str, clip_id: int, body: ClipPatchBody):
        _safe_child(clips_root, project_id)
        patch = body.model_dump(exclude_unset=True)
        if "status" in patch and patch["status"] not in ("new", "kept", "rejected"):
            raise HTTPException(status_code=400, detail="status must be 'new', 'kept', or 'rejected'")
        updated = update_clip(clips_root, project_id, clip_id, patch)
        if updated is None:
            raise HTTPException(status_code=404, detail="Clip not found")
        return updated

    @app.get("/api/projects/{project_id}/clips/{clip_id}/download")
    def api_download_clip(project_id: str, clip_id: int):
        project_dir = _safe_child(clips_root, project_id)
        project = load_project(clips_root, project_id)
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        clip = next((c for c in project.get("clips", []) if c.get("id") == clip_id), None)
        if clip is None:
            raise HTTPException(status_code=404, detail="Clip not found")
        file_path = _safe_child(project_dir, clip["file"])
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail="Clip video file missing")
        download_name = f"{project['name']}_{clip['file']}"
        return FileResponse(file_path, media_type="video/mp4", filename=download_name)

    @app.get("/api/jobs")
    def api_list_jobs():
        return jobs.list_jobs()

    @app.get("/api/jobs/{job_id}")
    def api_get_job(job_id: str):
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(job_id: str):
        job = jobs.cancel(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return job.to_dict()

    @app.get("/api/jobs/{job_id}/events")
    async def api_job_events(job_id: str):
        sub = jobs.subscribe(job_id)
        if sub is None:
            raise HTTPException(status_code=404, detail="Job not found")
        history, queue = sub

        async def event_stream():
            try:
                for evt in history:
                    yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
                while True:
                    try:
                        evt = await asyncio.wait_for(queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    if evt is None:
                        break
                    yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            finally:
                jobs.unsubscribe(job_id, queue)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.get("/api/browse")
    def api_browse(path: str = Query(default="")):
        try:
            return browse_path(path)
        except FileNotFoundError as err:
            raise HTTPException(status_code=404, detail=str(err)) from err
        except PermissionError as err:
            raise HTTPException(status_code=403, detail=str(err)) from err

    @app.post("/api/pick-file")
    def api_pick_file(body: PickFileBody | None = None):
        try:
            chosen = pick_video_file(body.initial_path if body else None)
            return {"path": chosen}
        except RuntimeError as err:
            raise HTTPException(status_code=500, detail=str(err)) from err

    @app.get("/api/storage")
    def api_storage():
        return storage_info(clips_root)

    @app.post("/api/storage/cleanup")
    def api_storage_cleanup(body: CleanupBody | None = None):
        pid = body.project_id if body else None
        if pid:
            _safe_child(clips_root, pid)
        return cleanup_storage(
            clips_root,
            project_id=pid,
            include_base=bool(body.include_base) if body else False,
        )

    @app.get("/api/settings")
    def api_get_settings():
        return get_public_settings(clips_root)

    @app.post("/api/settings")
    def api_update_settings(body: SettingsPatchBody):
        updates = body.model_dump(exclude_unset=True)
        cleaned = {k: v for k, v in updates.items() if v is not None}
        save_settings(cleaned, clips_root)
        return get_public_settings(clips_root)

    @app.post("/api/settings/test")
    def api_test_key(body: TestKeyBody):
        ok, msg = test_api_key(body.provider, body.api_key)
        return {"ok": ok, "message": msg}

    @app.post("/api/settings/detect-key")
    def api_detect_key(body: DetectKeyBody):
        """Which company a pasted transcription key belongs to (tested live)."""
        return detect_key_provider(body.api_key)

    @app.get("/media/{project_id}/{rel_path:path}")
    def serve_media(project_id: str, rel_path: str):
        file_path = _safe_child(clips_root, project_id, rel_path)
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(file_path)

    @app.get("/fonts/{font_file}")
    def serve_font(font_file: str):
        # The dashboard, FFmpeg and Remotion all use this one copy of the caption fonts.
        target = _safe_child(FONTS_DIR, font_file)
        if not target.is_file() or target.suffix not in (".ttf", ".css"):
            raise HTTPException(status_code=404, detail="Font not found")
        media_type = "text/css" if target.suffix == ".css" else "font/ttf"
        return FileResponse(target, media_type=media_type)

    # Serve built React app if present.
    dist_path = Path(web_dist).resolve()
    if dist_path.is_dir() and (dist_path / "index.html").is_file():
        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            if full_path.startswith(("api/", "media/")):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (dist_path / full_path).resolve()
            if full_path and candidate.is_file() and dist_path in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist_path / "index.html")

    return app


def main() -> None:
    import uvicorn

    host = "127.0.0.1"
    port = int(os.environ.get("REELCUT_PORT") or os.environ.get("CLIPPER_PORT") or "8000")
    print(f"ReelCut dashboard running at http://{host}:{port}", flush=True)
    uvicorn.run(create_app(), host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
