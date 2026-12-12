"""Background jobs with a streamed event log.

Each pipeline stage runs in a worker thread and appends events (a new source found, a part
catalogued, a failure mode identified, a photo tagged...). The UI polls
`GET /robots/{id}/jobs/{job_id}?since=N` and animates each new event, so what you see on
screen is the system actually working, not a script.

Jobs live in memory while running and are persisted to the store when they finish, so a
page reload still shows the full log of the last run.
"""
from __future__ import annotations

import threading
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable

from .store import store

_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="job")
_LIVE: dict[str, "Job"] = {}
_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Job:
    def __init__(self, ws: str, robot_id: str, kind: str) -> None:
        self.id = uuid.uuid4().hex[:12]
        self.ws = ws
        self.robot_id = robot_id
        self.kind = kind
        self.status = "running"        # running | done | error
        self.error: str | None = None
        self.events: list[dict] = []
        self.started_at = _now()
        self.finished_at: str | None = None
        self._lock = threading.Lock()

    # --- event helpers used by stages ---
    def emit(self, type: str, **data: Any) -> None:
        with self._lock:
            self.events.append({"i": len(self.events), "t": _now(), "type": type, **data})

    def log(self, text: str, level: str = "info") -> None:
        self.emit("log", text=text, level=level)

    def stage(self, stage: str, status: str, label: str = "") -> None:
        self.emit("stage", stage=stage, status=status, label=label)

    def view(self, since: int = 0) -> dict:
        with self._lock:
            return {
                "id": self.id, "robot_id": self.robot_id, "kind": self.kind, "status": self.status,
                "error": self.error, "started_at": self.started_at, "finished_at": self.finished_at,
                "events": self.events[since:], "next": len(self.events),
            }


def start(ws: str, robot_id: str, kind: str, fn: Callable[[Job], None],
          on_finish: Callable[[Job], None] | None = None) -> Job:
    job = Job(ws, robot_id, kind)
    with _LOCK:
        _LIVE[job.id] = job

    def run() -> None:
        try:
            fn(job)
            job.status = "done"
        except Exception as e:  # surface the failure in the UI log
            job.status = "error"
            job.error = f"{type(e).__name__}: {e}"
            job.log(job.error, level="error")
            traceback.print_exc()
        finally:
            job.finished_at = _now()
            store.put_job(ws, job.id, job.view())
            if on_finish:
                try:
                    on_finish(job)
                except Exception:
                    traceback.print_exc()

    _POOL.submit(run)
    return job


def get(ws: str, job_id: str, since: int = 0) -> dict | None:
    with _LOCK:
        job = _LIVE.get(job_id)
    if job and job.ws == ws:
        return job.view(since)
    saved = store.get_job(ws, job_id)
    if saved:
        saved = dict(saved)
        saved["events"] = saved["events"][since:]
        return saved
    return None


def running_for(ws: str, robot_id: str) -> list[dict]:
    with _LOCK:
        return [j.view(len(j.events)) for j in _LIVE.values()
                if j.ws == ws and j.robot_id == robot_id and j.status == "running"]
