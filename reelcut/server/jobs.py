"""Single-worker FIFO job queue running each pipeline job in its own subprocess."""

import asyncio
import json
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from reelcut.server.projects import load_project, save_project
from reelcut.server.worker import EVENT_PREFIX


@dataclass
class Job:
    id: str
    project_id: str
    settings: dict
    status: str = "queued"  # queued | running | done | cancelled | error
    stage: str = "queued"
    percent: float = 0.0
    message: str = "Waiting in queue..."
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    error: str | None = None
    clip_index: int = 0
    clip_total: int = 0
    logs: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        now = self.finished_at or time.time()
        elapsed = round(now - self.started_at, 1) if self.started_at else 0.0
        return {
            "id": self.id,
            "project_id": self.project_id,
            "status": self.status,
            "stage": self.stage,
            "percent": self.percent,
            "message": self.message,
            "elapsed": elapsed,
            "error": self.error,
            "clip_index": self.clip_index,
            "clip_total": self.clip_total,
            "logs": self.logs[-150:],
        }


class JobManager:
    """Runs one subprocess worker at a time; queues additional jobs in order."""

    def __init__(self, clips_root: Path, runner_cmd=None):
        self.clips_root = clips_root
        self._runner_cmd = runner_cmd
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._queue: deque[str] = deque()
        self._active_job_id: str | None = None
        self._active_proc: subprocess.Popen | None = None
        self._cancel_requested: set[str] = set()
        self._subscribers: dict[str, list[tuple[asyncio.AbstractEventLoop, asyncio.Queue]]] = {}
        self._wakeup = threading.Event()
        self._stop = False
        self._thread = threading.Thread(target=self._loop, daemon=True, name="reelcut-job-queue")
        self._thread.start()

    def enqueue(self, project_id: str, settings: dict | None = None, mark_project: bool = True) -> Job:
        with self._lock:
            is_render_clip = bool((settings or {}).get("__job_kind") == "render_clip")
            target_clip_id = (settings or {}).get("__clip_id")
            # Avoid duplicate active jobs for the same project (or same clip render).
            for j in self._jobs.values():
                if j.project_id == project_id and j.status in ("queued", "running"):
                    if not is_render_clip:
                        return j
                    if j.settings.get("__job_kind") == "render_clip" and j.settings.get("__clip_id") == target_clip_id:
                        return j

            job_id = uuid.uuid4().hex[:10]
            job = Job(id=job_id, project_id=project_id, settings=settings or {})
            self._jobs[job_id] = job
            self._queue.append(job_id)

            if mark_project and not is_render_clip:
                proj = load_project(self.clips_root, project_id)
                if proj is not None:
                    proj["status"] = "queued"
                    proj["error"] = None
                    save_project(self.clips_root, proj)

            self._push_event_locked(job, {"type": "status", **job.to_dict()})
            self._wakeup.set()
            return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def active_for_project(self, project_id: str) -> Job | None:
        with self._lock:
            # Prefer running/queued, else latest finished.
            matches = [j for j in self._jobs.values() if j.project_id == project_id]
            for j in matches:
                if j.status in ("running", "queued"):
                    return j
            return matches[-1] if matches else None

    def list_jobs(self) -> list[dict]:
        with self._lock:
            return [j.to_dict() for j in reversed(list(self._jobs.values()))]

    def cancel(self, job_id: str) -> Job | None:
        proc_to_kill = None
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            if job.status == "queued":
                try:
                    self._queue.remove(job_id)
                except ValueError:
                    pass
                job.status = "cancelled"
                job.stage = "cancelled"
                job.message = "Cancelled before starting"
                job.finished_at = time.time()
                self._restore_project_status(job.project_id)
                self._push_event_locked(job, {"type": "cancelled", **job.to_dict()})
                return job
            if job.status == "running" and self._active_job_id == job_id:
                self._cancel_requested.add(job_id)
                job.message = "Cancelling..."
                proc_to_kill = self._active_proc
                self._push_event_locked(job, {"type": "status", **job.to_dict()})

        if proc_to_kill is not None:
            self._terminate_process(proc_to_kill)
        return self.get(job_id)

    def subscribe(self, job_id: str) -> tuple[list[dict], asyncio.Queue] | None:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue()
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            history = list(job.events)
            if job.status in ("queued", "running"):
                self._subscribers.setdefault(job_id, []).append((loop, q))
            else:
                q.put_nowait(None)  # signal EOF right after history
            return history, q

    def unsubscribe(self, job_id: str, q: asyncio.Queue) -> None:
        with self._lock:
            subs = self._subscribers.get(job_id)
            if subs:
                self._subscribers[job_id] = [(lp, sq) for lp, sq in subs if sq is not q]

    def shutdown(self) -> None:
        self._stop = True
        self._wakeup.set()
        with self._lock:
            proc = self._active_proc
        if proc is not None:
            self._terminate_process(proc)

    def _terminate_process(self, proc: subprocess.Popen) -> None:
        try:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
        except OSError:
            pass

    def _restore_project_status(self, project_id: str) -> None:
        proj = load_project(self.clips_root, project_id)
        if proj is not None and proj.get("status") in ("queued", "working"):
            proj["status"] = "ready" if proj.get("clips") else "new"
            save_project(self.clips_root, proj)

    def _push_event_locked(self, job: Job, event: dict, close: bool = False) -> None:
        job.events.append(event)
        if len(job.events) > 300:
            job.events = job.events[-300:]
        for loop, q in list(self._subscribers.get(job.id, [])):
            try:
                loop.call_soon_threadsafe(q.put_nowait, event)
                if close:
                    loop.call_soon_threadsafe(q.put_nowait, None)
            except RuntimeError:
                pass
        if close:
            self._subscribers.pop(job.id, None)

    def _build_cmd(self, job: Job) -> list[str]:
        if self._runner_cmd is not None:
            return self._runner_cmd(job, self.clips_root)
        return [
            sys.executable,
            "-m",
            "reelcut.server.worker",
            str(self.clips_root),
            job.project_id,
            json.dumps(job.settings, ensure_ascii=False),
        ]

    def _loop(self) -> None:
        while not self._stop:
            job_id = None
            with self._lock:
                if self._queue:
                    job_id = self._queue.popleft()
                else:
                    self._wakeup.clear()
            if job_id is None:
                self._wakeup.wait(timeout=0.5)
                continue
            self._run_job(job_id)

    def _run_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.status != "queued":
                return
            job.status = "running"
            job.stage = "starting"
            job.message = "Starting worker..."
            job.started_at = time.time()
            self._active_job_id = job_id
            self._push_event_locked(job, {"type": "status", **job.to_dict()})
            cmd = self._build_cmd(job)

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            with self._lock:
                self._active_proc = proc

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                if line.startswith(EVENT_PREFIX):
                    try:
                        evt = json.loads(line[len(EVENT_PREFIX):])
                    except ValueError:
                        evt = {"type": "log", "line": line}
                    self._handle_worker_event(job_id, evt)
                else:
                    self._handle_worker_event(job_id, {"type": "log", "line": line})

            rc = proc.wait()
        except Exception as err:
            rc = 1
            self._handle_worker_event(job_id, {"type": "error", "message": str(err)})

        with self._lock:
            self._active_proc = None
            self._active_job_id = None
            job = self._jobs[job_id]
            cancelled = job_id in self._cancel_requested
            self._cancel_requested.discard(job_id)
            job.finished_at = time.time()

            if cancelled:
                job.status = "cancelled"
                job.stage = "cancelled"
                job.message = "Cancelled"
                self._restore_project_status(job.project_id)
                self._push_event_locked(job, {"type": "cancelled", **job.to_dict()}, close=True)
            elif rc == 0 and job.status != "error":
                job.status = "done"
                job.stage = "done"
                job.percent = 100.0
                if job.message == "Starting worker...":
                    job.message = "Done"
                self._push_event_locked(job, {"type": "done", **job.to_dict()}, close=True)
            else:
                job.status = "error"
                job.stage = "error"
                if not job.error:
                    job.error = f"Worker exited with code {rc}"
                job.message = job.error
                self._restore_project_status(job.project_id)
                self._push_event_locked(job, {"type": "error", **job.to_dict()}, close=True)

    def _handle_worker_event(self, job_id: str, evt: dict) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            etype = evt.get("type")
            if etype == "progress":
                job.stage = evt.get("stage", job.stage)
                job.percent = float(evt.get("percent", job.percent))
                job.message = evt.get("message", job.message)
                if "clip_index" in evt:
                    job.clip_index = int(evt["clip_index"])
                if "clip_total" in evt:
                    job.clip_total = int(evt["clip_total"])
                self._push_event_locked(job, {"type": "progress", **job.to_dict()})
            elif etype == "clip_done":
                self._push_event_locked(job, evt)
            elif etype == "log":
                text = evt.get("line", "")
                if text:
                    job.logs.append(text)
                    if len(job.logs) > 300:
                        job.logs = job.logs[-300:]
                    self._push_event_locked(job, {"type": "log", "line": text})
            elif etype == "error":
                job.error = evt.get("message", "Unknown error")
                job.message = job.error
                job.logs.append(f"ERROR: {job.error}")
            elif etype == "done":
                job.percent = 100.0
                job.message = evt.get("message") or f"Done — {evt.get('clips', 0)} clip(s) ready"
