"""SQLite-backed store, partitioned by workspace.

Hacky on purpose: every record is a JSON blob in one table. Good enough for a demo
on a single Railway volume; replace with real tables/Postgres when it matters.

DATA_DIR (default ./data) holds `alloyed.db` and uploaded photos. On Railway,
mount a volume at /data and set DATA_DIR=/data.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel

from .models import Device, Diagnosis, FailureMap, SyncEvent, WorkspaceSettings

T = TypeVar("T", bound=BaseModel)

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace TEXT NOT NULL,
    kind      TEXT NOT NULL,   -- device | failure_map | sync | diagnosis | push | settings
    key       TEXT NOT NULL,   -- device id, or '' for workspace-level records
    data      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS records_lookup ON records (workspace, kind, key, seq);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()

    # --- primitives ---
    def _replace(self, ws: str, kind: str, key: str, data: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM records WHERE workspace=? AND kind=? AND key=?", (ws, kind, key))
            self._db.execute("INSERT INTO records (workspace, kind, key, data) VALUES (?,?,?,?)", (ws, kind, key, data))

    def _append(self, ws: str, kind: str, key: str, data: str) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT INTO records (workspace, kind, key, data) VALUES (?,?,?,?)", (ws, kind, key, data))

    def _rows(self, ws: str, kind: str, key: str | None = None, limit: int | None = None,
              newest_first: bool = False) -> list[str]:
        sql = "SELECT data FROM records WHERE workspace=? AND kind=?"
        args: list = [ws, kind]
        if key is not None:
            sql += " AND key=?"
            args.append(key)
        sql += " ORDER BY seq " + ("DESC" if newest_first or limit else "ASC")
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        with self._lock:
            rows = [r[0] for r in self._db.execute(sql, args)]
        return rows[::-1] if limit and not newest_first else rows

    def _one(self, ws: str, kind: str, key: str, model: type[T]) -> T | None:
        rows = self._rows(ws, kind, key, limit=1, newest_first=True)
        return model.model_validate_json(rows[0]) if rows else None

    # --- devices ---
    def put_device(self, ws: str, d: Device) -> None:
        self._replace(ws, "device", d.id, d.model_dump_json())

    def get_device(self, ws: str, device_id: str) -> Device | None:
        return self._one(ws, "device", device_id, Device)

    def list_devices(self, ws: str) -> list[Device]:
        return [Device.model_validate_json(r) for r in self._rows(ws, "device")]

    # --- failure maps ---
    def put_failure_map(self, ws: str, m: FailureMap) -> None:
        self._replace(ws, "failure_map", m.device_id, m.model_dump_json())

    def get_failure_map(self, ws: str, device_id: str) -> FailureMap | None:
        return self._one(ws, "failure_map", device_id, FailureMap)

    # --- syncs ---
    def add_sync(self, ws: str, e: SyncEvent) -> None:
        self._append(ws, "sync", e.device_id, e.model_dump_json())

    def list_syncs(self, ws: str, device_id: str, limit: int = 1000) -> list[SyncEvent]:
        return [SyncEvent.model_validate_json(r) for r in self._rows(ws, "sync", device_id, limit=limit)]

    # --- diagnoses ---
    def add_diagnosis(self, ws: str, d: Diagnosis) -> None:
        self._append(ws, "diagnosis", d.device_id, d.model_dump_json())

    def latest_diagnosis(self, ws: str, device_id: str) -> Diagnosis | None:
        return self._one(ws, "diagnosis", device_id, Diagnosis)

    def count_diagnoses(self, ws: str) -> int:
        with self._lock:
            return self._db.execute("SELECT count(*) FROM records WHERE workspace=? AND kind='diagnosis'",
                                    (ws,)).fetchone()[0]

    # --- integration push receipts ---
    def add_push(self, ws: str, device_id: str, receipt: dict) -> None:
        self._append(ws, "push", device_id, json.dumps(receipt))

    def list_pushes(self, ws: str, device_id: str) -> list[dict]:
        return [json.loads(r) for r in self._rows(ws, "push", device_id, newest_first=True)]

    # --- robots (the agent pipeline's per-robot record; artifacts live as files, see robots/files.py) ---
    def put_robot(self, ws: str, robot: dict) -> None:
        self._replace(ws, "robot", robot["id"], json.dumps(robot))

    def get_robot(self, ws: str, robot_id: str) -> dict | None:
        rows = self._rows(ws, "robot", robot_id, limit=1, newest_first=True)
        return json.loads(rows[0]) if rows else None

    def list_robots(self, ws: str) -> list[dict]:
        return [json.loads(r) for r in self._rows(ws, "robot")]

    def delete_robot(self, ws: str, robot_id: str) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM records WHERE workspace=? AND kind='robot' AND key=?", (ws, robot_id))

    # --- finished background jobs (event logs) ---
    def put_job(self, ws: str, job_id: str, view: dict) -> None:
        self._replace(ws, "job", job_id, json.dumps(view))

    def get_job(self, ws: str, job_id: str) -> dict | None:
        rows = self._rows(ws, "job", job_id, limit=1, newest_first=True)
        return json.loads(rows[0]) if rows else None

    # --- workspace settings (incl. per-workspace API keys) ---
    def get_settings(self, ws: str) -> WorkspaceSettings:
        return self._one(ws, "settings", "", WorkspaceSettings) or WorkspaceSettings()

    def put_settings(self, ws: str, s: WorkspaceSettings) -> None:
        self._replace(ws, "settings", "", s.model_dump_json())


store = Store(os.getenv("DB_PATH") or DATA_DIR / "alloyed.db")
