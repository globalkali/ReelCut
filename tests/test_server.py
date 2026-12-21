import json
import shutil
import subprocess
import sys
import time

import pytest
from fastapi.testclient import TestClient

from reelcut.server.app import create_app


def _make_av_video(path):
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=navy:s=320x180:r=15:d=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", str(path),
        ],
        check=True,
    )


def test_legacy_cli_folder_is_auto_discovered(tmp_path):
    legacy = tmp_path / "my_podcast"
    legacy.mkdir()
    (legacy / "clips.json").write_text(
        json.dumps([{
            "file": "clip_01.mp4",
            "start": 10.0,
            "end": 35.0,
            "duration": 25.0,
            "score": 11.2,
            "text": "Why does nobody talk about this? Full text here.",
        }]),
        encoding="utf-8",
    )
    (legacy / "clip_01.mp4").write_bytes(b"fake-mp4-data")

    app = create_app(clips_root=tmp_path)
    with TestClient(app) as client:
        res = client.get("/api/projects")
        assert res.status_code == 200
        projects = res.json()
        assert len(projects) == 1
        proj = projects[0]
        assert proj["id"] == "my_podcast"
        assert proj["status"] == "ready"
        assert len(proj["clips"]) == 1
        assert proj["clips"][0]["title"] == "Why does nobody talk about this?"

        # Keep/reject persists to project.json
        patch = client.patch("/api/projects/my_podcast/clips/1", json={"status": "kept"})
        assert patch.status_code == 200
        assert patch.json()["status"] == "kept"

        # Range request works on media endpoint
        media = client.get("/media/my_podcast/clip_01.mp4", headers={"Range": "bytes=0-3"})
        assert media.status_code == 206
        assert media.content == b"fake"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_create_project_browse_and_storage_cleanup(tmp_path):
    media_dir = tmp_path / "videos"
    media_dir.mkdir()
    clips_dir = tmp_path / "clips"
    video = media_dir / "demo talk.mp4"
    _make_av_video(video)

    app = create_app(clips_root=clips_dir)
    with TestClient(app) as client:
        # Browse finds the video file
        b = client.get("/api/browse", params={"path": str(media_dir)})
        assert b.status_code == 200
        names = [e["name"] for e in b.json()["entries"]]
        assert "demo talk.mp4" in names

        # Create project without copying source video
        created = client.post("/api/projects", json={"source_path": str(video)})
        assert created.status_code == 201
        proj = created.json()
        assert proj["id"] == "demo talk"
        assert proj["status"] == "new"
        assert proj["duration"] == pytest.approx(3.0, abs=0.3)
        assert (clips_dir / "demo talk" / "thumb.jpg").is_file()

        # Simulate leftover work folder and clean it up
        work = clips_dir / "demo talk" / "_clipper_work"
        work.mkdir()
        (work / "temp.bin").write_bytes(b"x" * 4096)

        st = client.get("/api/storage").json()
        assert st["work_bytes"] >= 4096
        cleaned = client.post("/api/storage/cleanup", json={}).json()
        assert cleaned["freed_bytes"] >= 4096
        assert not work.exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_job_queue_sse_progress_and_cancel(tmp_path):
    clips_dir = tmp_path / "clips"
    video = tmp_path / "src.mp4"
    _make_av_video(video)

    # Fast mock worker that emits progress events and sleeps briefly so we can test cancel too.
    worker_script = tmp_path / "mock_worker.py"
    worker_script.write_text(
        "import json, sys, time\n"
        "mode = json.loads(sys.argv[3]).get('mode', 'ok')\n"
        "def emit(t, **d): print('__REELCUT_EVENT__:' + json.dumps({'type': t, **d}), flush=True)\n"
        "emit('progress', stage='transcribing', percent=50, message='Halfway')\n"
        "if mode == 'slow':\n"
        "    time.sleep(10)\n"
        "emit('done', clips=1, failed=0)\n",
        encoding="utf-8",
    )

    def mock_cmd(job, root):
        return [sys.executable, str(worker_script), str(root), job.project_id, json.dumps(job.settings)]

    app = create_app(clips_root=clips_dir, runner_cmd=mock_cmd)
    with TestClient(app) as client:
        p = client.post("/api/projects", json={"source_path": str(video)}).json()

        # 1. Normal completion + SSE event stream
        job = client.post(f"/api/projects/{p['id']}/run", json={"settings": {"mode": "ok"}}).json()
        with client.stream("GET", f"/api/jobs/{job['id']}/events") as stream:
            events = [
                json.loads(line[6:])
                for line in stream.iter_lines()
                if line.startswith("data: ")
            ]
        types = [e["type"] for e in events]
        assert "progress" in types
        assert "done" in types

        # 2. Mid-run cancel stops the worker promptly
        slow_job = client.post(f"/api/projects/{p['id']}/run", json={"settings": {"mode": "slow"}}).json()
        time.sleep(0.25)
        cancelled = client.post(f"/api/jobs/{slow_job['id']}/cancel")
        assert cancelled.status_code == 200
        # Wait briefly for worker thread to observe termination
        for _ in range(30):
            snap = client.get(f"/api/jobs/{slow_job['id']}").json()
            if snap["status"] == "cancelled":
                break
            time.sleep(0.1)
        assert snap["status"] == "cancelled"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_phase2_transcript_manual_clip_edit_and_single_clip_rerender(tmp_path):
    clips_dir = tmp_path / "clips"
    video = tmp_path / "talk.mp4"
    _make_av_video(video)

    app = create_app(clips_root=clips_dir)
    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"source_path": str(video)}).json()
        pid = proj["id"]

        # Seed a transcript file for the project
        (clips_dir / pid / "transcript.json").write_text(
            json.dumps({
                "key": {"size": 1, "mtime": 1, "model": "base", "language": "en"},
                "language": "en",
                "words": [
                    ["Hello", 0.2, 0.6],
                    ["world", 0.7, 1.2],
                    ["from", 1.3, 1.7],
                    ["clipper.", 1.8, 2.4],
                ],
            }),
            encoding="utf-8",
        )

        # 1. Transcript endpoint returns word list
        tr = client.get(f"/api/projects/{pid}/transcript")
        assert tr.status_code == 200
        assert len(tr.json()["words"]) == 4

        # 2. Source video streams with HTTP Range support
        src = client.get(f"/api/projects/{pid}/source", headers={"Range": "bytes=0-15"})
        assert src.status_code == 206
        assert len(src.content) == 16

        # 3. Create manual clip from transcript range & render via real worker
        created = client.post(
            f"/api/projects/{pid}/clips",
            json={"start": 0.2, "end": 2.4, "tighten": False, "layout": "crop", "auto_render": True},
        )
        assert created.status_code == 201
        clip = created.json()["clip"]
        job = created.json()["job"]
        assert clip["id"] == 1
        assert len(clip["words"]) == 4

        # Wait for real single-clip cut + burn worker to finish
        for _ in range(120):
            snap = client.get(f"/api/jobs/{job['id']}").json()
            if snap["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.25)
        assert snap["status"] == "done", snap

        updated_proj = client.get(f"/api/projects/{pid}").json()
        c1 = updated_proj["clips"][0]
        assert c1["base_file"] == "base/clip_01.mp4"
        assert (clips_dir / pid / "base" / "clip_01.mp4").is_file()
        assert (clips_dir / pid / "clip_01.mp4").is_file()

        # 4. Fix a caption word & re-render caption-only (fast path, recut=False)
        edited_words = [["FIXED", 0.0, 0.4], ["world", 0.5, 1.0]]
        patched = client.patch(
            f"/api/projects/{pid}/clips/1",
            json={"words": edited_words, "style": {"font": "Arial Black", "highlight": "00E5FF", "font_size": 84}},
        )
        assert patched.status_code == 200
        assert patched.json()["text"] == "FIXED world"

        rerender = client.post(f"/api/projects/{pid}/clips/1/render", json={"recut": False}).json()
        for _ in range(120):
            snap2 = client.get(f"/api/jobs/{rerender['id']}").json()
            if snap2["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.25)
        assert snap2["status"] == "done", snap2

        # 5. Delete clip cleans up files
        deleted = client.delete(f"/api/projects/{pid}/clips/1")
        assert deleted.status_code == 200
        assert not (clips_dir / pid / "clip_01.mp4").exists()


def test_pick_file_endpoint_returns_selected_path(tmp_path, monkeypatch):
    import reelcut.server.app as srv

    monkeypatch.setattr(srv, "pick_video_file", lambda initial_path=None: r"E:\videos\clip.mp4")
    app = create_app(clips_root=tmp_path)
    with TestClient(app) as client:
        res = client.post("/api/pick-file", json={"initial_path": r"E:\videos"})
        assert res.status_code == 200
        assert res.json() == {"path": r"E:\videos\clip.mp4"}


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_upload_project_streams_video_and_creates_project(tmp_path, monkeypatch):
    import shutil as _shutil
    monkeypatch.setattr(
        _shutil,
        "disk_usage",
        lambda p: type("Usage", (), {"free": 10 * 1024 * 1024 * 1024, "total": 100 * 1024 * 1024 * 1024, "used": 0})(),
    )
    src = tmp_path / "sample upload.mp4"
    _make_av_video(src)
    clips_dir = tmp_path / "clips"

    app = create_app(clips_root=clips_dir)
    with TestClient(app) as client:
        res = client.post(
            "/api/projects/upload",
            params={"filename": "sample upload.mp4", "auto_start": "false"},
            content=src.read_bytes(),
            headers={"Content-Type": "application/octet-stream"},
        )
        assert res.status_code == 201, res.text
        proj = res.json()
        assert proj["id"] == "sample upload"
        assert proj["status"] == "new"
        assert (clips_dir / "sample upload" / "source.mp4").is_file()
        assert (clips_dir / "sample upload" / "thumb.jpg").is_file()


def test_worker_run_pipeline_job_succeeds_without_name_errors(tmp_path, monkeypatch):
    import reelcut.server.worker as worker_mod
    from reelcut.models import Word
    from reelcut.server.projects import create_project

    clips_dir = tmp_path / "clips"
    src = tmp_path / "dummy.mp4"
    src.write_bytes(b"dummy video content")

    import reelcut.server.projects as proj_mod
    monkeypatch.setattr(proj_mod, "has_audio", lambda p: True)
    monkeypatch.setattr(proj_mod, "probe_duration", lambda p: 60.0)
    monkeypatch.setattr(proj_mod, "make_thumbnail", lambda v, d, **kw: True)

    p = create_project(clips_dir, str(src), name="test proj")
    pid = p["id"]

    # Mock transcribe_video to return words directly
    def mock_transcribe(*args, **kwargs):
        words = [
            Word(f"w{i}.", float(i), float(i + 0.8), speaker=0)
            for i in range(30)
        ]
        return "en", words, False

    monkeypatch.setattr(worker_mod, "transcribe_video", mock_transcribe)

    # Mock cut_clip and caption_clip so no real FFmpeg is needed
    from reelcut.pipeline import CutResult
    def mock_cut(*args, **kwargs):
        return CutResult(
            video_path=src,
            start=0.0,
            end=10.0,
            tightened=False,
            words=[Word("w0.", 0.0, 0.8)],
        )

    monkeypatch.setattr(worker_mod, "cut_clip", mock_cut)
    monkeypatch.setattr(worker_mod, "caption_clip", lambda *args, **kwargs: 10.0)
    monkeypatch.setattr(worker_mod, "make_thumbnail", lambda *args, **kwargs: True)
    monkeypatch.setattr(worker_mod, "probe_duration", lambda p: 60.0)
    monkeypatch.setattr(worker_mod, "has_audio", lambda p: True)

    # Run the worker job directly - should succeed without any NameError
    exit_code = worker_mod.run_pipeline_job(
        clips_dir, pid, {"clips": 1, "min": 5, "max": 15, "tighten": False}
    )
    assert exit_code == 0


def test_worker_emit_handles_both_dict_and_kwargs(capsys):
    import reelcut.server.worker as worker_mod

    # Positional dict (as called by pipeline.py / llm.py on_event)
    worker_mod.emit("test_event", {"foo": "bar", "count": 42})
    captured = capsys.readouterr().out
    assert '__REELCUT_EVENT__:{"type": "test_event", "foo": "bar", "count": 42}' in captured

    # Kwargs (as called by progress or emit("log", line="..."))
    worker_mod.emit("log", line="hello world")
    captured = capsys.readouterr().out
    assert '__REELCUT_EVENT__:{"type": "log", "line": "hello world"}' in captured

    # Both combined
    worker_mod.emit("mixed", {"extra": 1}, line="msg")
    captured = capsys.readouterr().out
    assert '"type": "mixed"' in captured
    assert '"extra": 1' in captured
    assert '"line": "msg"' in captured

