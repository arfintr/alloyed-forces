"""Incident MCAP + Alloy push.

An incident is everything an engineer needs to replay a problem: the robot, its failure
tree, the latest validated inspection, the live-debug conversation, photo evidence and any
real-sync telemetry. It is written as one MCAP (JSON messages with typed JSON schemas) so
Alloy ingests it as a mission (Alloy turns MCAP into SQL tables; JSON stays plain files).

Alloy rules (apps/api/app/integrations/alloy.py): type every schema leaf and never change a
field's type between files. Every field below is always present with a fixed type.
"""
from __future__ import annotations

import json
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from mcap.writer import Writer

from ..integrations.alloy import ROOT_PATH, AlloyIntegration
from ..models import WorkspaceSettings
from ..store import store
from . import files

S, I, N, B = {"type": "string"}, {"type": "integer"}, {"type": "number"}, {"type": "boolean"}

TOPICS: dict[str, tuple[str, dict]] = {
    "/robot/info": ("morpheus.RobotInfo", {"robot_id": S, "robot_model": S, "name": S, "summary": S,
                                           "part_count": I, "mode_count": I, "photo_count": I}),
    "/failure_tree/modes": ("morpheus.FailureMode", {"id": S, "title": S, "family": S, "mechanism": S,
                                                     "visual_sufficiency": S, "severity_hint": I, "detections": S}),
    "/inspection/findings": ("morpheus.Finding", {"priority_rank": I, "failure_mode_id": S, "title": S, "part_id": S,
                                                  "status": S, "severity": S, "risk_score": I, "ttf_bucket": S,
                                                  "ttf_hours_min": N, "time_to_failure": S, "summary": S,
                                                  "recommended_action": S, "evidence_photo_count": I}),
    "/evidence/photos": ("morpheus.PhotoEvidence", {"failure_mode_id": S, "photo": S, "annotated": S, "caption": S}),
    "/incident/report": ("morpheus.IncidentReport", {"session_id": S, "symptom": S, "reported_at": S}),
    "/debug/turns": ("morpheus.DebugTurn", {"session_id": S, "turn": I, "operator_input": S, "stage": S, "verdict": S,
                                            "top_hypothesis": S, "top_confidence": S, "evidence_request": S,
                                            "recommended_fix": S}),
    "/telemetry/signals": ("morpheus.Signal", {"source": S, "key": S, "value_number": N, "value_text": S, "is_number": B}),
}


def _schema(name: str, props: dict) -> bytes:
    return json.dumps({"title": name, "type": "object", "properties": props, "required": list(props)}).encode()


def build_incident(ws: str, rid: str, session_id: str | None) -> dict:
    robot = store.get_robot(ws, rid)
    manifest = files.read(ws, rid, "manifest", {}) or {}
    tree = files.read(ws, rid, "failure_tree", {}) or {}
    report = files.read(ws, rid, "inspection_report", {}) or {}
    ann = files.read(ws, rid, "photo_annotations", {}) or {}
    sessions = files.read(ws, rid, "debug_sessions", []) or []
    sess = next((s for s in sessions if s["id"] == session_id), sessions[-1] if sessions else None)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"{rid}_{stamp}_incident.mcap"
    out = files.sub(ws, rid, "incidents") / name
    t0 = time.time_ns()
    seq = {"n": 0}
    counts: dict[str, int] = {}

    with open(out, "wb") as fh:
        w = Writer(fh)
        w.start(profile="", library="morpheus")
        chans = {}
        for topic, (sname, props) in TOPICS.items():
            sid = w.register_schema(name=sname, encoding="jsonschema", data=_schema(sname, props))
            chans[topic] = w.register_channel(topic=topic, message_encoding="json", schema_id=sid,
                                              metadata={"robot_id": rid})

        def put(topic: str, msg: dict) -> None:
            props = TOPICS[topic][1]
            clean = {}
            for k, spec in props.items():
                v = msg.get(k)
                if spec is I:
                    clean[k] = int(v or 0)
                elif spec is N:
                    clean[k] = float(v or 0)
                elif spec is B:
                    clean[k] = bool(v)
                else:
                    clean[k] = "" if v is None else str(v)
            seq["n"] += 1
            ts = t0 + seq["n"] * 1_000_000
            w.add_message(channel_id=chans[topic], log_time=ts, publish_time=ts, sequence=seq["n"], data=json.dumps(clean).encode())
            counts[topic] = counts.get(topic, 0) + 1

        put("/robot/info", {"robot_id": rid, "robot_model": robot.get("model"), "name": robot.get("name"),
                            "summary": manifest.get("summary"), "part_count": len(manifest.get("parts_catalog", [])),
                            "mode_count": len(tree.get("modes", [])), "photo_count": (robot.get("counts") or {}).get("photos", 0)})
        for m in tree.get("modes", []):
            put("/failure_tree/modes", {**m, "detections": ",".join(m.get("detections", []))})
        for m in report.get("validated_failure_modes", []):
            put("/inspection/findings", {"priority_rank": m["priority_rank"], "failure_mode_id": m["failure_mode_id"],
                                         "title": m["failure_mode_title"], "part_id": m["part_id"], "status": m["status"],
                                         "severity": m["severity"], "risk_score": m["risk_score"], "ttf_bucket": m["ttf_bucket"],
                                         "ttf_hours_min": m["ttf_hours_min"], "time_to_failure": m["time_to_failure_estimate"],
                                         "summary": m["summary"], "recommended_action": m["recommended_action"],
                                         "evidence_photo_count": len(m["evidence_photos"])})
        for e in ann.get("entries", []):
            for ap in e.get("annotated_photos", []):
                put("/evidence/photos", {"failure_mode_id": e["failure_mode_id"], "photo": ap["photo"],
                                         "annotated": ap["annotated_path"], "caption": ap["caption"]})
        if sess:
            put("/incident/report", {"session_id": sess["id"], "symptom": sess["report"], "reported_at": sess["created_at"]})
            for i, t in enumerate(sess["turns"]):
                r = t["result"]
                top = (r.get("ranked_hypotheses") or [{}])[0]
                req = (r.get("evidence_requests") or [{}])[0]
                put("/debug/turns", {"session_id": sess["id"], "turn": i + 1, "operator_input": t["user"], "stage": r.get("stage"),
                                     "verdict": r.get("verdict"), "top_hypothesis": f"{top.get('failure_mode_id', '')} {top.get('title', '')}".strip(),
                                     "top_confidence": top.get("confidence"), "evidence_request": req.get("ask"),
                                     "recommended_fix": r.get("recommended_fix")})
        for ev in store.list_syncs(ws, rid, limit=500):
            for k, v in ev.signals.items():
                isnum = isinstance(v, (int, float)) and not isinstance(v, bool)
                put("/telemetry/signals", {"source": ev.source, "key": k, "value_number": v if isnum else 0,
                                           "value_text": "" if isnum else str(v), "is_number": isnum})
        w.finish()

    meta = {"source": "morpheus", "robot_id": rid, "robot_model": robot.get("model", ""), "robot_name": robot.get("name", ""),
            "session_id": sess["id"] if sess else "", "symptom": sess["report"] if sess else "",
            "confirmed": (report.get("counts") or {}).get("confirmed", 0), "suspected": (report.get("counts") or {}).get("suspected", 0)}
    return {"file": name, "bytes": out.stat().st_size, "topics": counts, "messages": sum(counts.values()),
            "session_id": sess["id"] if sess else None, "metadata": meta, "created_at": datetime.now(timezone.utc).isoformat()}


async def push_incident(ws: str, rid: str, incident: dict, settings: WorkspaceSettings) -> dict:
    alloy = AlloyIntegration()
    key = alloy.api_key(settings)
    if not key:
        raise RuntimeError("Add an Alloy API key in Settings to push.")
    src = files.sub(ws, rid, "incidents") / incident["file"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = f"{ROOT_PATH}/{rid}/incidents/{stamp}"
    with tempfile.TemporaryDirectory(prefix="alloy-incident-") as tmp:
        (Path(tmp) / "incident.mcap").write_bytes(src.read_bytes())
        (Path(tmp) / "metadata.json").write_text(json.dumps(incident["metadata"], indent=2), encoding="utf-8")
        async with alloy._connect(key) as st:
            result = await st.upload_folder(tmp, path=path, overwrite=False)
    receipt = {"integration": "alloy", "kind": "incident", "path": result.session.path, "prefix": result.session.prefix,
               "files": [f.key for f in result.files], "bytes": result.total_bytes,
               "pushed_at": datetime.now(timezone.utc).isoformat(), "app_url": alloy_app_url()}
    store.add_push(ws, rid, receipt)
    return receipt


async def push_bundle(ws: str, rid: str, settings: WorkspaceSettings) -> dict:
    """Push the robot's whole artifact bundle (manifest, tree, report, forecast) + a snapshot MCAP."""
    alloy = AlloyIntegration()
    key = alloy.api_key(settings)
    if not key:
        raise RuntimeError("Add an Alloy API key in Settings to push.")
    snap = build_incident(ws, rid, session_id="__none__")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = f"{ROOT_PATH}/{rid}/snapshots/{stamp}"
    with tempfile.TemporaryDirectory(prefix="alloy-bundle-") as tmp:
        for k in ("manifest", "failure_tree", "inspection_report", "forecast", "as_built", "shotlist"):
            data = files.read(ws, rid, k)
            if data is not None:
                (Path(tmp) / files.ARTIFACTS[k]).write_text(json.dumps(data, indent=2), encoding="utf-8")
        (Path(tmp) / "snapshot.mcap").write_bytes((files.sub(ws, rid, "incidents") / snap["file"]).read_bytes())
        (Path(tmp) / "metadata.json").write_text(json.dumps(snap["metadata"], indent=2), encoding="utf-8")
        async with alloy._connect(key) as st:
            result = await st.upload_folder(tmp, path=path, overwrite=False)
    receipt = {"integration": "alloy", "kind": "snapshot", "path": result.session.path, "prefix": result.session.prefix,
               "files": [f.key for f in result.files], "bytes": result.total_bytes,
               "pushed_at": datetime.now(timezone.utc).isoformat(), "app_url": alloy_app_url()}
    store.add_push(ws, rid, receipt)
    return receipt


def alloy_app_url() -> str:
    import os
    from ..integrations.alloy import DEFAULT_APP_URL
    return os.getenv("ALLOY_APP_URL", DEFAULT_APP_URL)

