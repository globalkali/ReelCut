import json
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from reelcut.media import download

from reelcut.server import app as server

from reelcut.server import worker
from reelcut.media.download import LinkError, is_link, link_info
from reelcut.server.projects import create_link_project, load_project
from reelcut.server.app import create_app


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL: returns `info`, or raises `error`."""

    info: dict | None = None
    error: Exception | None = None

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download=False):
        if self.error:
            raise self.error
        return self.info


@pytest.fixture
def fake_ydl(monkeypatch):
    import yt_dlp

    FakeYDL.info, FakeYDL.error = None, None
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


def test_is_link():
    assert is_link("https://www.youtube.com/watch?v=abc")
    assert is_link("  http://youtu.be/abc  ")
    assert not is_link("youtube.com/watch?v=abc")
    assert not is_link(r"C:\videos\talk.mp4")
    assert not is_link("")
    assert not is_link(None)


def test_link_info_reads_title_length_and_size(fake_ydl):
    fake_ydl.info = {
        "title": " A talk ", "duration": 754, "webpage_url": "https://www.youtube.com/watch?v=x",
        "requested_formats": [{"filesize": 100}, {"filesize_approx": 20}], "channel": "Chan",
    }
    info = link_info("https://youtu.be/x")
    assert info == {"url": "https://www.youtube.com/watch?v=x", "title": "A talk", "duration": 754.0,
                    "size_bytes": 120, "uploader": "Chan"}


@pytest.mark.parametrize("info, message", [
    ({"_type": "playlist", "title": "p"}, "playlist"),
    ({"title": "x", "is_live": True}, "Live"),
    (None, "No video"),
])
def test_link_info_rejects_unusable_links(fake_ydl, info, message):
    fake_ydl.info = info
    with pytest.raises(LinkError, match=message):
        link_info("https://example.com/v")


def test_link_info_reports_site_errors_cleanly(fake_ydl):
    fake_ydl.error = RuntimeError("\x1b[0;31mERROR:\x1b[0m [youtube] abc: Video unavailable\nmore detail")
    with pytest.raises(LinkError) as err:
        link_info("https://www.youtube.com/watch?v=abc")
    assert str(err.value) == "[youtube] abc: Video unavailable"
    with pytest.raises(LinkError, match="http"):
        link_info("not a link")


def test_link_project_waits_for_download_and_has_a_safe_folder_name(tmp_path):
    title = "Why You Can't Focus 🧠🔥 | Dr. Someone " + "x" * 100
    p = create_link_project(tmp_path, {"url": "https://youtu.be/x", "title": title, "duration": 61.234},
                            {"clips": 3, "language": ""})
    assert p["source_path"] is None and p["source_url"] == "https://youtu.be/x"
    assert p["name"] == title                       # the real title is kept for display
    assert "🧠" not in p["id"] and len(p["id"]) <= 80
    assert p["settings"]["clips"] == 3 and not p["settings"]["language"]
    assert load_project(tmp_path, p["id"])["duration"] == 61.23


def test_from_link_endpoint_queues_the_right_job(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "link_info", lambda url: {
        "url": url, "title": "Talk", "duration": 30.0, "size_bytes": 1000, "uploader": None})
    seen = []

    def mock_cmd(job, root):
        seen.append(job.settings)
        return [sys.executable, "-c", "pass"]

    app = create_app(clips_root=tmp_path / "clips", runner_cmd=mock_cmd)
    with TestClient(app) as client:
        assert client.post("/api/link-info", json={"url": "https://youtu.be/a"}).json()["title"] == "Talk"
        made = client.post("/api/projects/from-link",
                           json={"url": "https://youtu.be/a", "settings": {"clips": 2}, "auto_start": False})
        assert made.status_code == 201
        assert made.json()["source_url"] == "https://youtu.be/a"
        run = client.post(f"/api/projects/{made.json()['id']}/run", json={})
        assert run.status_code == 200                   # a link project can start before it has a file
    assert seen and seen[0] == {"__job_kind": "download"}


def test_from_link_endpoint_refuses_videos_bigger_than_free_space(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "link_info", lambda url: {
        "url": url, "title": "Huge", "duration": 9e4, "size_bytes": 10 ** 15, "uploader": None})
    app = create_app(clips_root=tmp_path, runner_cmd=lambda job, root: [sys.executable, "-c", "pass"])
    with TestClient(app) as client:
        res = client.post("/api/projects/from-link", json={"url": "https://youtu.be/a"})
    assert res.status_code == 400 and "free" in res.json()["detail"]
    assert not any(tmp_path.iterdir())                 # no half-made project left behind


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_download_job_fetches_video_and_records_it(tmp_path, monkeypatch, capsys):
    sample = tmp_path / "sample.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-f", "lavfi", "-i", "color=navy:s=320x180:r=15:d=2",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    "-c:a", "aac", str(sample)], check=True)

    def fake_download(url, dest_dir, on_progress=None):
        on_progress(0.5, "Downloading video 50%...")
        out = dest_dir / "source.mp4"
        shutil.copyfile(sample, out)
        return out

    monkeypatch.setattr(download, "download_video", fake_download)
    root = tmp_path / "clips"
    p = create_link_project(root, {"url": "https://youtu.be/a", "title": "Talk", "duration": 0})
    assert worker.main([str(root), p["id"], json.dumps({"__job_kind": "download"})]) == 0

    saved = load_project(root, p["id"])
    assert saved["source_path"].endswith("source.mp4") and saved["status"] == "new"
    assert abs(saved["duration"] - 2.0) < 0.2 and saved["thumbnail"] == "thumb.jpg"
    events = [json.loads(line.split(":", 1)[1]) for line in capsys.readouterr().out.splitlines()
              if line.startswith(worker.EVENT_PREFIX)]
    assert any(e.get("stage") == "downloading" and e.get("percent") == 50.0 for e in events)
    assert events[-1]["type"] == "done"
