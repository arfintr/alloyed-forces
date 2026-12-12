"""Robots: the working version of the Morpheus flow.

    POST /robots                         onboard (model name + optional local docs folder / uploaded docs)
    GET  /robots, /robots/{id}           fleet + one robot (with which artifacts exist and running jobs)
    GET  /robots/{id}/artifacts/{key}    robot_manifest / failure_tree / image_tags / ... as JSON
    GET  /robots/{id}/jobs/{job}?since=  streamed job events (the UI polls this)
    POST /robots/{id}/photos             real-sync: upload photos, starts tagging + as-built + shot plan
    POST /robots/{id}/diagnose           parallel inspection -> validated report -> annotated evidence -> forecast
    POST /robots/{id}/debug              one live-debug turn (L0..L3)
    POST /robots/{id}/incidents          build the incident MCAP (and push it to Alloy)
    POST /robots/{id}/push/alloy         push the whole bundle to Alloy
    GET  /robots/{id}/file/{area}/{path} photos / annotated / docs folder / incident files (`?ws=` for <img>)
"""
from __future__ import annotations

import re
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import jobs, llm as llm_mod
from ..robots import files, incident, pipeline
from ..store import store
from ..workspace import workspace

router = APIRouter(prefix="/robots", tags=["robots"])

MAX_UPLOAD = 25 * 1024 * 1024
MAX_PHOTOS = 80


def _robot(rid: str, ws: str) -> dict:
    r = store.get_robot(ws, rid)
    if not r:
        raise HTTPException(404, "robot not found")
    return r


def _llm(ws: str):
    try:
        return llm_mod.make_llm(store.get_settings(ws))
    except llm_mod.LLMNotConfigured as e:
        raise HTTPException(400, str(e))


def _busy(ws: str, rid: str) -> None:
    if jobs.running_for(ws, rid):
        raise HTTPException(409, "a job is already running for this robot")


def _view(ws: str, r: dict) -> dict:
    base = files.robot_dir(ws, r["id"])
    present = {k: (base / fname).exists() for k, fname in files.ARTIFACTS.items()}
    return {**r, "artifacts": present, "running": jobs.running_for(ws, r["id"])}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "robot"


async def _save(upload: UploadFile, dest: Path) -> Path:
    data = await upload.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"{upload.filename}: files must be under 25 MB")
    name = Path(upload.filename or "file").name
    p = dest / name
    p.write_bytes(data)
    return p


# ------------------------------------------------------------------ fleet / robot
@router.get("")
def list_robots(ws: str = Depends(workspace)) -> list[dict]:
    return [_view(ws, r) for r in sorted(store.list_robots(ws), key=lambda r: r.get("created_at", ""))]


@router.post("")
async def create_robot(
    model: str = Form(..., min_length=2, max_length=120),
    name: str = Form("", max_length=120),
    docs_folder: str = Form("", max_length=500),
    research: bool = Form(True),
    deep_parts: bool = Form(True),
    docs: list[UploadFile] = File(default=[]),
    ws: str = Depends(workspace),
) -> dict:
    llm = _llm(ws)
    folder = docs_folder.strip().strip('"')
    if folder:
        if not files.local_folders_allowed():
            raise HTTPException(400, "Local folders are disabled on this server (set ALLOW_LOCAL_FOLDERS=true).")
        if not Path(folder).is_dir():
            raise HTTPException(400, f"Folder not found on the server: {folder}")
        folder = str(Path(folder).resolve())
    rid = f"{_slug(name or model)}-{uuid.uuid4().hex[:6]}"
    robot = {"id": rid, "name": name.strip() or model.strip(), "model": model.strip(), "docs_folder": folder or None,
             "research": research, "deep_parts": deep_parts, "status": "onboarding", "phase": "sim",
             "created_at": pipeline.now(), "counts": {}, "urdf": None}
    store.put_robot(ws, robot)
    doc_dir = files.sub(ws, rid, "docs")
    for d in docs:
        if d.filename:
            await _save(d, doc_dir)
    job = jobs.start(ws, rid, "onboard", lambda j: pipeline.run_onboarding(j, ws, rid, llm, research, deep_parts),
                     on_finish=lambda j: j.status == "error" and pipeline.update_robot(ws, rid, status="error"))
    pipeline.update_robot(ws, rid, last_jobs={"onboard": job.id})
    return {"robot": _view(ws, store.get_robot(ws, rid)), "job_id": job.id}


@router.get("/{rid}")
def read_robot(rid: str, ws: str = Depends(workspace)) -> dict:
    return _view(ws, _robot(rid, ws))


@router.delete("/{rid}")
def delete_robot(rid: str, ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    store.delete_robot(ws, rid)
    shutil.rmtree(files.ROOT / ws / rid, ignore_errors=True)
    return {"deleted": rid}


@router.get("/{rid}/artifacts/{key}")
def artifact(rid: str, key: str, ws: str = Depends(workspace)):
    _robot(rid, ws)
    if key not in files.ARTIFACTS:
        raise HTTPException(404, "unknown artifact")
    data = files.read(ws, rid, key)
    if data is None:
        raise HTTPException(404, f"{key} not generated yet")
    return data


@router.get("/{rid}/jobs/{job_id}")
def job(rid: str, job_id: str, since: int = 0, ws: str = Depends(workspace)) -> dict:
    v = jobs.get(ws, job_id, since)
    if not v or v["robot_id"] != rid:
        raise HTTPException(404, "job not found")
    return v


def _start(ws: str, rid: str, kind: str, fn) -> dict:
    _busy(ws, rid)
    j = jobs.start(ws, rid, kind, fn)
    r = store.get_robot(ws, rid)
    pipeline.update_robot(ws, rid, last_jobs={**(r.get("last_jobs") or {}), kind: j.id})
    return {"job_id": j.id}


@router.post("/{rid}/onboard")
def rerun_onboarding(rid: str, ws: str = Depends(workspace)) -> dict:
    r = _robot(rid, ws)
    llm = _llm(ws)
    return _start(ws, rid, "onboard", lambda j: pipeline.run_onboarding(j, ws, rid, llm, r.get("research", True), r.get("deep_parts", True)))


# ------------------------------------------------------------------ real-sync
@router.post("/{rid}/photos")
async def upload_photos(rid: str, photos: list[UploadFile] = File(...), ws: str = Depends(workspace)) -> dict:
    r = _robot(rid, ws)
    if r.get("status") != "ready":
        raise HTTPException(409, "finish onboarding first")
    _busy(ws, rid)
    llm = _llm(ws)
    dest = files.sub(ws, rid, "photos")
    if len(list(dest.iterdir())) + len(photos) > MAX_PHOTOS:
        raise HTTPException(413, f"at most {MAX_PHOTOS} photos per robot")
    saved = []
    for p in photos:
        if Path(p.filename or "").suffix.lower() not in files.IMG_EXT:
            raise HTTPException(400, f"{p.filename}: photos must be JPG, PNG or WebP")
        saved.append((await _save(p, dest)).name)
    out = _start(ws, rid, "sync", lambda j: pipeline.run_sync(j, ws, rid, llm))
    return {**out, "saved": saved}


@router.post("/{rid}/sync")
def rerun_sync(rid: str, ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    llm = _llm(ws)
    return _start(ws, rid, "sync", lambda j: pipeline.run_sync(j, ws, rid, llm))


# ------------------------------------------------------------------ diagnose
class DiagnoseBody(BaseModel):
    prompt: str = Field("full inspection for all failure modes", max_length=500)


@router.post("/{rid}/diagnose")
def diagnose(rid: str, body: DiagnoseBody, ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    llm = _llm(ws)
    return _start(ws, rid, "diagnose", lambda j: pipeline.run_diagnose(j, ws, rid, llm, body.prompt))


# ------------------------------------------------------------------ live debug + incidents
@router.post("/{rid}/debug")
async def debug(rid: str, report: str = Form("", max_length=2000), session_id: str = Form(""),
                evidence: str = Form("", max_length=4000), photo: UploadFile | None = File(default=None),
                ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    if not report.strip() and not session_id:
        raise HTTPException(400, "describe the problem")
    llm = _llm(ws)
    ppath = None
    if photo and photo.filename:
        ppath = await _save(photo, files.sub(ws, rid, "debug"))
    import asyncio
    try:
        return await asyncio.to_thread(pipeline.debug_turn, ws, rid, llm, report.strip(), session_id or None, evidence.strip(), ppath)
    except llm_mod.LLMError as e:
        raise HTTPException(502, str(e))


@router.get("/{rid}/debug")
def debug_sessions(rid: str, ws: str = Depends(workspace)) -> list[dict]:
    _robot(rid, ws)
    return files.read(ws, rid, "debug_sessions", []) or []


class IncidentBody(BaseModel):
    session_id: str | None = None
    push: bool = True


@router.post("/{rid}/incidents")
async def make_incident(rid: str, body: IncidentBody, ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    inc = incident.build_incident(ws, rid, body.session_id)
    inc["download"] = f"/robots/{rid}/file/incidents/{inc['file']}"
    if body.push:
        try:
            inc["alloy"] = await incident.push_incident(ws, rid, inc, store.get_settings(ws))
        except Exception as e:
            inc["alloy_error"] = f"{type(e).__name__}: {e}"
    return inc


@router.post("/{rid}/push/alloy")
async def push_alloy(rid: str, ws: str = Depends(workspace)) -> dict:
    _robot(rid, ws)
    try:
        return await incident.push_bundle(ws, rid, store.get_settings(ws))
    except Exception as e:
        raise HTTPException(502, f"Alloy push failed: {type(e).__name__}: {e}")


@router.get("/{rid}/pushes")
def pushes(rid: str, ws: str = Depends(workspace)) -> list[dict]:
    _robot(rid, ws)
    return store.list_pushes(ws, rid)


# ------------------------------------------------------------------ files
@router.get("/{rid}/file/{area}/{path:path}")
def file(rid: str, area: str, path: str, ws: str = Depends(workspace)):
    r = _robot(rid, ws)
    if area == "folder":
        if not r.get("docs_folder") or not files.local_folders_allowed():
            raise HTTPException(404, "no docs folder")
        base = Path(r["docs_folder"])
    elif area in ("photos", "annotated", "docs", "incidents", "debug"):
        base = files.sub(ws, rid, area)
    else:
        raise HTTPException(404, "unknown area")
    p = files.safe_join(base, path)
    if not p or not p.is_file():
        raise HTTPException(404, "file not found")
    return FileResponse(p, headers={"Cache-Control": "private, max-age=300"})
