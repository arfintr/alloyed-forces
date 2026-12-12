"""The agent pipeline: one function per workflow step, each a background job that streams events.

Stage map (prompts/AGENT_PIPELINE.md):
    onboarding   1A research + local docs/CAD scan -> parts catalog -> per-part research -> 1B failure tree
    real-sync    2C tag + dedupe photos -> 2A as-built reconciliation -> 2B missing-shot plan
    diagnose     4A per-photo assessment -> 4B validate + rank -> 4C grounded callouts -> forecast
    debug        6  one L0..L3 turn (synchronous, see router)
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from ..jobs import Job
from ..llm import Part
from ..store import store
from . import files, prompts
from .render import render_annotated_photo

WORKERS = 6
SEV_SCORE = {"critical": 9, "high": 7, "medium": 5, "low": 3}
TTF_DEFAULT_H = {"immediate": 0.5, "short_term": 5, "medium_term": 50, "long_term": 300, "unknown": 9999}
STATUSES = {"confirmed", "suspected", "inconclusive", "not_detected"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ====================================================================== robot record helpers
def update_robot(ws: str, rid: str, **fields: Any) -> dict:
    r = store.get_robot(ws, rid) or {"id": rid}
    r.update(fields)
    store.put_robot(ws, r)
    return r


def refresh_counts(ws: str, rid: str) -> dict:
    manifest = files.read(ws, rid, "manifest", {}) or {}
    tree = files.read(ws, rid, "failure_tree", {}) or {}
    tags = files.read(ws, rid, "image_tags", {}) or {}
    report = files.read(ws, rid, "inspection_report", {}) or {}
    vfm = report.get("validated_failure_modes", [])
    st = lambda s: sum(1 for m in vfm if m.get("status") == s)
    counts = {
        "parts": len(manifest.get("parts_catalog", [])), "modes": len(tree.get("modes", [])),
        "compounds": len(tree.get("compounds", [])), "photos": len(tags.get("photos", [])),
        "confirmed": st("confirmed"), "suspected": st("suspected"), "inconclusive": st("inconclusive"),
        "cleared": st("not_detected"),
    }
    top = next((m for m in sorted(vfm, key=lambda m: m.get("priority_rank", 999))
                if m.get("status") in ("confirmed", "suspected")), None)
    return update_robot(ws, rid, counts=counts,
                        top_priority=f"#{top['priority_rank']} {top['failure_mode_id']} {top['failure_mode_title']}" if top else None)


# ====================================================================== small utils
def _s(x: Any, default: str = "") -> str:
    return x.strip() if isinstance(x, str) else (default if x is None else str(x))


def _list(x: Any) -> list:
    return x if isinstance(x, list) else ([] if x is None else [x])


def _int(x: Any, default: int, lo: int = 1, hi: int = 10) -> int:
    try:
        return max(lo, min(hi, int(round(float(x)))))
    except (TypeError, ValueError):
        return default


def _float(x: Any, default: float) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def llm_image(path: Path, max_side: int = 1600) -> Part:
    """Downscaled JPEG for the model (keeps requests small; the original stays for annotation)."""
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=85)
    return Part(buf.getvalue(), "image/jpeg")


def ahash(path: Path) -> int:
    im = ImageOps.exif_transpose(Image.open(path)).convert("L").resize((16, 16))
    px = list(im.tobytes())
    avg = sum(px) / len(px)
    return sum(1 << i for i, p in enumerate(px) if p > avg)


def parse_urdf(path: Path, folder: Path) -> dict:
    root = ET.parse(path).getroot()
    links = [l.get("name") for l in root.findall("link") if l.get("name")]
    joints = []
    for jn in root.findall("joint"):
        lim = jn.find("limit")
        joints.append({"name": jn.get("name"), "type": jn.get("type"),
                       "parent": (jn.find("parent").get("link") if jn.find("parent") is not None else None),
                       "child": (jn.find("child").get("link") if jn.find("child") is not None else None),
                       "lower": _float(lim.get("lower"), 0) if lim is not None else None,
                       "upper": _float(lim.get("upper"), 0) if lim is not None else None})
    meshes = sorted({m.get("filename") for m in root.iter("mesh") if m.get("filename")})
    return {"path": str(path.relative_to(folder)).replace("\\", "/"), "name": root.get("name"),
            "links": links, "joints": joints, "mesh_count": len(meshes)}


def pick_urdf(candidates: list[Path], folder: Path, job: Job) -> dict | None:
    best = None
    for p in candidates:
        if p.suffix.lower() == ".xacro":
            continue
        try:
            info = parse_urdf(p, folder)
        except Exception:
            continue
        score = len(info["links"]) + (5 if info["mesh_count"] else 0) + (2 if "calib" in p.name.lower() else 0)
        if not best or score > best[0]:
            best = (score, info)
    if best:
        job.log(f"URDF selected: {best[1]['path']} ({len(best[1]['links'])} links, {len(best[1]['joints'])} joints)")
    return best[1] if best else None


# ====================================================================== normalizers
def normalize_manifest(raw: dict, robot: dict, research_data: dict | None, sources: list[dict], urdf: dict | None) -> dict:
    parts, seen = [], set()
    cats = {"structural", "actuator", "electronics", "sensor", "power", "fastener", "cable", "other"}
    for i, p in enumerate(_list(raw.get("parts_catalog"))):
        if not isinstance(p, dict):
            continue
        pid = _s(p.get("id")) or f"X{i + 1}"
        while pid in seen:
            pid += "'"
        seen.add(pid)
        cat = _s(p.get("category"), "other").lower()
        parts.append({
            "id": pid, "name": _s(p.get("name"), pid), "category": cat if cat in cats else "other",
            "description": _s(p.get("description")), "material": _s(p.get("material")),
            "part_number": _s(p.get("part_number")), "urdf_link": _s(p.get("urdf_link")),
            "specs": p.get("specs") if isinstance(p.get("specs"), dict) else {},
        })
    subsystems = [{"id": _s(s.get("id"), f"S{i + 1}"), "name": _s(s.get("name"), f"Subsystem {i + 1}"),
                   "parts": [x for x in _list(s.get("parts")) if x in seen]}
                  for i, s in enumerate(_list(raw.get("subsystems"))) if isinstance(s, dict)]
    return {
        "schema_version": "1", "robot_id": robot["id"], "robot_model": robot["model"],
        "summary": _s(raw.get("summary")) or _s((research_data or {}).get("summary")),
        "robot_type": _s(raw.get("robot_type")) or _s((research_data or {}).get("robot_type"), "other"),
        "materials": _s(raw.get("materials")), "default_pose": _s(raw.get("default_pose")),
        "subsystems": subsystems, "parts_catalog": parts,
        "key_facts": _list((research_data or {}).get("key_facts")),
        "known_issues": _list((research_data or {}).get("known_issues")),
        "cad": {"urdf": urdf, "docs_folder": robot.get("docs_folder")},
        "sources": sources, "generated_at": now(),
    }


def normalize_tree(raw: dict, manifest: dict) -> dict:
    part_ids = {p["id"] for p in manifest.get("parts_catalog", [])}
    fams = {"actuator", "structural", "electronics", "fastener"}
    modes, seen = [], set()
    for i, m in enumerate(_list(raw.get("modes"))):
        if not isinstance(m, dict):
            continue
        mid = _s(m.get("id")) or f"X-{i + 1}"
        if mid in seen:
            continue
        seen.add(mid)
        fam = _s(m.get("family")).lower()
        vs = _s(m.get("visual_sufficiency"), "suspect").lower()
        modes.append({
            "id": mid, "title": _s(m.get("title"), mid), "family": fam if fam in fams else "electronics",
            "mechanism": _s(m.get("mechanism")),
            "applicable_parts": [p for p in _list(m.get("applicable_parts")) if p in part_ids],
            "detections": [d for d in _list(m.get("detections")) if isinstance(d, str)],
            "visual_sufficiency": vs if vs in ("confirm", "suspect", "none") else "suspect",
            "visual_cues": _s(m.get("visual_cues")), "false_positive_warnings": _s(m.get("false_positive_warnings")),
            "severity_hint": _int(m.get("severity_hint"), 5),
        })
    compounds = [{"id": _s(c.get("id"), f"C-{i + 1}"), "title": _s(c.get("title")),
                  "referenced_modes": [x for x in _list(c.get("referenced_modes")) if x in seen], "why": _s(c.get("why"))}
                 for i, c in enumerate(_list(raw.get("compounds"))) if isinstance(c, dict)]
    return {"schema_version": "1", "robot_model": manifest.get("robot_model"),
            "detection_modalities": prompts.DETECTION_MODALITIES, "modes": modes, "compounds": compounds,
            "subsystems": manifest.get("subsystems", []), "generated_at": now()}


def normalize_report(raw: dict, tree: dict, goal: str, photos: list[str]) -> dict:
    modes_by_id = {m["id"]: m for m in tree.get("modes", [])}
    out = []
    for m in _list(raw.get("validated_failure_modes")):
        if not isinstance(m, dict):
            continue
        mid = _s(m.get("failure_mode_id"))
        status = _s(m.get("status"), "inconclusive").lower()
        sev = _s(m.get("severity"), "medium").lower()
        sev = sev if sev in SEV_SCORE else "medium"
        bucket = _s(m.get("ttf_bucket"), "unknown").lower()
        bucket = bucket if bucket in TTF_DEFAULT_H else "unknown"
        ss = _int(m.get("severity_score"), SEV_SCORE[sev])
        ls = _int(m.get("likelihood_score"), {"confirmed": 8, "suspected": 5}.get(status, 2))
        out.append({
            "failure_mode_id": mid,
            "failure_mode_title": _s(m.get("failure_mode_title")) or modes_by_id.get(mid, {}).get("title", mid),
            "part_id": _s(m.get("part_id")), "part_name": _s(m.get("part_name")),
            "status": status if status in STATUSES else "inconclusive",
            "confidence": _s(m.get("confidence"), "medium"), "severity": sev,
            "severity_score": ss, "likelihood_score": ls, "risk_score": ss * ls,
            "ttf_bucket": bucket, "ttf_hours_min": _float(m.get("ttf_hours_min"), TTF_DEFAULT_H[bucket]),
            "time_to_failure_estimate": _s(m.get("time_to_failure_estimate"), bucket.replace("_", " ")),
            "ttf_rationale": _s(m.get("ttf_rationale")),
            "evidence_photos": [p for p in _list(m.get("evidence_photos")) if p in photos],
            "summary": _s(m.get("summary")), "recommended_action": _s(m.get("recommended_action")),
        })
    # every tree mode accounted for
    covered = {m["failure_mode_id"] for m in out}
    for mid, tm in modes_by_id.items():
        if mid not in covered:
            out.append({"failure_mode_id": mid, "failure_mode_title": tm["title"], "part_id": ",".join(tm["applicable_parts"][:3]),
                        "part_name": "", "status": "inconclusive", "confidence": "low", "severity": "medium",
                        "severity_score": tm["severity_hint"], "likelihood_score": 2, "risk_score": tm["severity_hint"] * 2,
                        "ttf_bucket": "unknown", "ttf_hours_min": 9999, "time_to_failure_estimate": "unknown",
                        "ttf_rationale": "", "evidence_photos": [], "summary": "Not assessed from the photos.",
                        "recommended_action": "Check with: " + ", ".join(tm["detections"] or ["manual inspection"])})
    order = {"confirmed": 0, "suspected": 1, "inconclusive": 2, "not_detected": 3}
    out.sort(key=lambda m: (order[m["status"]], -m["risk_score"], m["ttf_hours_min"]))
    for i, m in enumerate(out):
        m["priority_rank"] = i + 1
    st = lambda s: sum(1 for m in out if m["status"] == s)
    return {
        "schema_version": "1", "run_id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"), "generated_at": now(),
        "prompt": goal, "executive_summary": _s(raw.get("executive_summary")),
        "counts": {"images_assessed": len(photos), "confirmed": st("confirmed"), "suspected": st("suspected"),
                   "inconclusive": st("inconclusive"), "not_detected": st("not_detected")},
        "validated_failure_modes": out,
        "compound_rollups": [c for c in _list(raw.get("compound_rollups")) if isinstance(c, dict)],
        "false_positives_filtered": [c for c in _list(raw.get("false_positives_filtered")) if isinstance(c, dict)],
        "coverage_gaps": [_s(c) for c in _list(raw.get("coverage_gaps"))],
        "recommended_next_captures": [_s(c) for c in _list(raw.get("recommended_next_captures"))],
    }


def compact_catalog(manifest: dict) -> list[dict]:
    return [{"id": p["id"], "name": p["name"], "category": p["category"]} for p in manifest.get("parts_catalog", [])]


# ====================================================================== 1. ONBOARDING
def run_onboarding(job: Job, ws: str, rid: str, llm: Any, research: bool = True, deep_parts: bool = True) -> None:
    robot = update_robot(ws, rid, status="onboarding")
    model = robot["model"]
    excerpts: list[tuple[str, str]] = []
    sources: list[dict] = []
    urdf = None

    # ---- 1A: local docs & CAD
    job.stage("1A", "running", "CAD, datasheets & docs")
    folder = Path(robot["docs_folder"]) if robot.get("docs_folder") else None
    if folder and folder.is_dir():
        scan = files.scan_folder(folder)
        job.log(f"Scanning {folder}: {len(scan['docs'])} docs, {len(scan['cad'])} CAD files, {len(scan['images'])} images")
        urdf = pick_urdf(scan["urdf"], folder, job)
        if urdf:
            job.emit("file", kind="urdf", name=urdf["path"], detail=f"{len(urdf['links'])} links · {len(urdf['joints'])} joints")
        for p in scan["cad"][:60]:
            if p.suffix.lower() not in (".urdf", ".xacro"):
                job.emit("file", kind="cad", name=str(p.relative_to(folder)).replace("\\", "/"))
        for p in scan["images"][:12]:
            rel = str(p.relative_to(folder)).replace("\\", "/")
            job.emit("file", kind="render", name=rel, path=rel)
        docs = sorted(scan["docs"], key=lambda p: (p.suffix.lower() != ".pdf", "readme" not in p.name.lower(), len(str(p))))
        budget = 60000
        for p in docs[:25]:
            text = files.doc_text(p, 8000)
            if not text.strip():
                continue
            rel = str(p.relative_to(folder)).replace("\\", "/")
            excerpts.append((rel, text))
            job.emit("file", kind="doc", name=rel, detail=f"{len(text):,} chars")
            budget -= len(text)
            if budget < 0:
                break
    elif robot.get("docs_folder"):
        job.log(f"Docs folder not found: {robot['docs_folder']}", level="warn")
    for p in sorted(files.sub(ws, rid, "docs").iterdir()):
        text = files.doc_text(p, 8000)
        excerpts.append((p.name, text))
        job.emit("file", kind="doc", name=p.name, detail="uploaded")
    job.stage("1A", "done")

    # ---- 1A: web research agent
    research_data = None
    if research:
        job.stage("research", "running", "Research agent: searching the web")
        have = f"The user also supplied {len(excerpts)} local documents." if excerpts else ""
        res = llm.json("stage1a_research", prompts.research(model, have), system=prompts.SYSTEM, search=True)
        research_data = res.data if isinstance(res.data, dict) else {}
        for s in _list(research_data.get("sources")) + res.sources:
            if isinstance(s, dict) and s.get("url") and s["url"] not in {x["url"] for x in sources}:
                src = {"title": _s(s.get("title"), s["url"]), "url": s["url"], "kind": _s(s.get("kind"), "web"), "why": _s(s.get("why"))}
                sources.append(src)
                job.emit("source", **src)
        for fact in _list(research_data.get("key_facts"))[:12]:
            job.log(f"fact: {fact}")
        job.stage("research", "done")

    # ---- 1A: parts catalog
    job.stage("catalog", "running", "Build parts catalog")
    raw = llm.json("stage1a_manifest", prompts.manifest(model, rid, excerpts, urdf, research_data), system=prompts.SYSTEM).data
    manifest = normalize_manifest(raw if isinstance(raw, dict) else {}, robot, research_data, sources, urdf)
    for p in manifest["parts_catalog"]:
        job.emit("part", part=p)
    files.write(ws, rid, "manifest", manifest)
    update_robot(ws, rid, urdf=urdf["path"] if urdf else None, summary=manifest["summary"], robot_type=manifest["robot_type"])
    job.stage("catalog", "done", f"{len(manifest['parts_catalog'])} parts")

    # ---- parts research agents (parallel)
    if deep_parts and manifest["parts_catalog"]:
        job.stage("parts", "running", "Part research agents")
        catalog = manifest["parts_catalog"]
        key_parts = [p for p in catalog if p["category"] not in ("fastener", "cable")] or catalog
        batches = [key_parts[i:i + 4] for i in range(0, min(len(key_parts), 24), 4)]
        by_id = {p["id"]: p for p in catalog}

        def research_batch(batch: list[dict]) -> Any:
            ask = [{"id": p["id"], "name": p["name"], "part_number": p["part_number"], "category": p["category"]} for p in batch]
            return llm.json("stage1a_part_research", prompts.part_research(model, ask), system=prompts.SYSTEM, search=True)

        with ThreadPoolExecutor(WORKERS) as pool:
            futs = [pool.submit(research_batch, b) for b in batches]
            for f in as_completed(futs):
                try:
                    res = f.result()
                except Exception as e:
                    job.log(f"part research failed: {e}", level="warn")
                    continue
                for pr in _list((res.data or {}).get("parts") if isinstance(res.data, dict) else []):
                    if not isinstance(pr, dict) or pr.get("id") not in by_id:
                        continue
                    srcs = [s for s in _list(pr.get("sources")) if isinstance(s, dict) and s.get("url")] or res.sources[:3]
                    by_id[pr["id"]]["research"] = {
                        "summary": _s(pr.get("summary")), "specs": pr.get("specs") if isinstance(pr.get("specs"), dict) else {},
                        "limits": _list(pr.get("limits")), "known_issues": _list(pr.get("known_issues")), "sources": srcs}
                    job.emit("part_research", id=pr["id"], name=by_id[pr["id"]]["name"], summary=_s(pr.get("summary")),
                             known_issues=_list(pr.get("known_issues"))[:3], sources=srcs[:3])
        files.write(ws, rid, "manifest", manifest)
        job.stage("parts", "done")

    # ---- 1B: failure tree
    job.stage("1B", "running", "Generate failure tree")
    raw_tree = llm.json("stage1b_failure_tree", prompts.failure_tree(model, manifest), system=prompts.SYSTEM).data
    tree = normalize_tree(raw_tree if isinstance(raw_tree, dict) else {}, manifest)
    for m in tree["modes"]:
        job.emit("mode", mode=m)
    for c in tree["compounds"]:
        job.emit("compound", compound=c)
    files.write(ws, rid, "failure_tree", tree)
    job.stage("1B", "done", f"{len(tree['modes'])} modes · {len(tree['compounds'])} compound")

    update_robot(ws, rid, status="ready", onboarded_at=now())
    refresh_counts(ws, rid)
    job.emit("done", summary=f"{len(manifest['parts_catalog'])} parts, {len(tree['modes'])} failure modes")


# ====================================================================== 2. REAL-SYNC
def run_sync(job: Job, ws: str, rid: str, llm: Any) -> None:
    robot = store.get_robot(ws, rid)
    model = robot["model"]
    manifest = files.read(ws, rid, "manifest", {})
    tree = files.read(ws, rid, "failure_tree", {})
    catalog = compact_catalog(manifest)
    photo_dir = files.sub(ws, rid, "photos")
    tags = files.read(ws, rid, "image_tags", {"photos": []})
    known = {t["file"]: t for t in tags["photos"]}
    all_photos = sorted(p for p in photo_dir.iterdir() if p.suffix.lower() in files.IMG_EXT)
    new = [p for p in all_photos if p.name not in known]

    # ---- 2C: dedupe + tag
    job.stage("2C", "running", f"Tag {len(new)} new photos")
    hashes = {t["file"]: t.get("ahash") for t in tags["photos"] if t.get("ahash") is not None}
    todo = []
    for p in new:
        h = ahash(p)
        dup = next((f for f, hh in hashes.items() if hh is not None and bin(h ^ hh).count("1") <= 6), None)
        hashes[p.name] = h
        if dup:
            entry = {"file": p.name, "ahash": h, "duplicate_of": dup, "parts": [], "view": "", "observations": []}
            known[p.name] = entry
            job.emit("photo", file=p.name, duplicate_of=dup, parts=[])
        else:
            todo.append((p, h))

    def tag_one(p: Path, h: int) -> dict:
        res = llm.json("stage2c_tag_photo", prompts.tag_photo(model, catalog, p.name), parts=[llm_image(p, 1280)], system=prompts.SYSTEM)
        d = res.data if isinstance(res.data, dict) else {}
        ids = {c["id"] for c in catalog}
        parts = [x for x in _list(d.get("parts")) if isinstance(x, dict) and x.get("id") in ids]
        return {"file": p.name, "ahash": h, "duplicate_of": None, "view": _s(d.get("view")), "pose_hint": _s(d.get("pose_hint")),
                "parts": [x["id"] for x in parts], "part_details": parts, "wiring": _list(d.get("wiring")),
                "fasteners": _list(d.get("fasteners")), "materials": _list(d.get("materials")),
                "observations": _list(d.get("observations")), "quality": _s(d.get("quality"), "usable")}

    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(tag_one, p, h): p for p, h in todo}
        for f in as_completed(futs):
            p = futs[f]
            try:
                entry = f.result()
            except Exception as e:
                job.log(f"{p.name}: tagging failed: {e}", level="warn")
                entry = {"file": p.name, "ahash": hashes[p.name], "duplicate_of": None, "parts": [], "observations": [], "error": str(e)}
            known[p.name] = entry
            job.emit("photo", file=p.name, parts=entry["parts"], view=entry.get("view", ""), observations=entry.get("observations", [])[:3])
            files.write(ws, rid, "image_tags", {"schema": "robot-image-tags/v1", "photos": sorted(known.values(), key=lambda t: t["file"])})
    tags = {"schema": "robot-image-tags/v1", "photos": sorted(known.values(), key=lambda t: t["file"])}
    files.write(ws, rid, "image_tags", tags)
    job.stage("2C", "done", f"{len(tags['photos'])} photos")

    unique = [t for t in tags["photos"] if not t.get("duplicate_of") and not t.get("error")]
    slim_tags = [{k: t.get(k) for k in ("file", "view", "parts", "wiring", "observations")} for t in unique]

    # ---- 2A: as-built
    job.stage("2A", "running", "Reconcile as-built twin")
    overview = sorted(unique, key=lambda t: -len(t.get("parts", [])))[:4]
    parts = [llm_image(photo_dir / t["file"], 1024) for t in overview]
    ab = llm.json("stage2a_as_built", prompts.as_built(model, catalog, slim_tags), parts=parts, system=prompts.SYSTEM).data
    ab = ab if isinstance(ab, dict) else {}
    as_built = {"wires": [w for w in _list(ab.get("wires")) if isinstance(w, dict)],
                "components": [c for c in _list(ab.get("components")) if isinstance(c, dict)],
                "notes": [n for n in _list(ab.get("notes")) if isinstance(n, dict)], "generated_at": now()}
    for w in as_built["wires"]:
        job.emit("added", kind="wire", name=_s(w.get("name")), detail=f"{_s(w.get('from'))} → {_s(w.get('to'))}", status=_s(w.get("status")))
    for c in as_built["components"]:
        job.emit("added", kind="component", name=_s(c.get("name")), detail=_s(c.get("attached_to")), in_stock_cad=bool(c.get("in_stock_cad")))
    for n in as_built["notes"]:
        job.emit("note", note=n)
    files.write(ws, rid, "as_built", as_built)
    job.stage("2A", "done")

    # ---- 2B: missing shots
    job.stage("2B", "running", "Plan missing photos")
    vis_modes = [{"id": m["id"], "title": m["title"], "parts": m["applicable_parts"], "cues": m["visual_cues"]}
                 for m in tree.get("modes", []) if m["visual_sufficiency"] != "none"]
    sl = llm.json("stage2b_shotlist", prompts.shotlist(model, catalog, slim_tags, vis_modes, as_built), system=prompts.SYSTEM).data
    batches = []
    for bi, b in enumerate(_list((sl or {}).get("batches") if isinstance(sl, dict) else [])):
        if not isinstance(b, dict):
            continue
        bid = _s(b.get("id")) or chr(65 + bi)
        shots = []
        for si, s in enumerate(_list(b.get("shots"))):
            if isinstance(s, dict):
                shot = {"id": _s(s.get("id")) or f"{bid}{si + 1}", "title": _s(s.get("title")), "why": _s(s.get("why")),
                        "highlight": _list(s.get("highlight")), "closes_modes": _list(s.get("closes_modes")), "tips": _s(s.get("tips"))}
                shots.append(shot)
                job.emit("shot", batch=bid, shot=shot)
        batches.append({"id": bid, "title": _s(b.get("title")), "pose": _s(b.get("pose")), "shots": shots})
    files.write(ws, rid, "shotlist", {"batches": batches, "generated_at": now()})
    job.stage("2B", "done", f"{sum(len(b['shots']) for b in batches)} shots")

    update_robot(ws, rid, phase="real", synced_at=now())
    refresh_counts(ws, rid)
    job.emit("done", summary=f"{len(unique)} unique photos tagged, {len(as_built['wires'])} cables, {len(as_built['components'])} add-ons")


# ====================================================================== 4. DIAGNOSE (+ forecast)
def run_diagnose(job: Job, ws: str, rid: str, llm: Any, goal: str) -> None:
    robot = store.get_robot(ws, rid)
    model = robot["model"]
    tree = files.read(ws, rid, "failure_tree", {})
    tags = files.read(ws, rid, "image_tags", {"photos": []})
    as_built = files.read(ws, rid, "as_built", {}) or {}
    photo_dir = files.sub(ws, rid, "photos")
    unique = [t for t in tags["photos"] if not t.get("duplicate_of") and not t.get("error")]
    if not unique:
        raise RuntimeError("No photos synced yet: run Real-Sync first.")
    vis = [m for m in tree.get("modes", []) if m["visual_sufficiency"] != "none"]
    notes = as_built.get("notes", [])[:20]

    # ---- 4A
    job.stage("4A", "running", f"Inspect {len(unique)} photos in parallel")

    def assess_one(t: dict) -> dict:
        parts = set(t.get("parts", []))
        applicable = [m for m in vis if not parts or not m["applicable_parts"] or parts & set(m["applicable_parts"])] or vis
        slim = [{k: m[k] for k in ("id", "title", "mechanism", "applicable_parts", "visual_cues", "false_positive_warnings")} for m in applicable]
        res = llm.json("stage4a_assess_image", prompts.assess(model, t["file"], goal, {k: t.get(k) for k in ("view", "parts", "observations")}, slim, notes),
                       parts=[llm_image(photo_dir / t["file"])], system=prompts.SYSTEM)
        d = res.data if isinstance(res.data, dict) else {}
        d["image"] = t["file"]
        d["findings"] = [f for f in _list(d.get("findings")) if isinstance(f, dict)]
        return d

    assessments = []
    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(assess_one, t): t for t in unique}
        for f in as_completed(futs):
            t = futs[f]
            try:
                a = f.result()
            except Exception as e:
                job.log(f"{t['file']}: assessment failed: {e}", level="warn")
                continue
            assessments.append(a)
            flagged = [x for x in a["findings"] if x.get("status") in ("confirmed", "suspected")]
            job.emit("assessment", image=t["file"], findings=len(a["findings"]), flagged=len(flagged),
                     modes=sorted({x.get("failure_mode_id") for x in flagged if x.get("failure_mode_id")}))
    job.stage("4A", "done", f"{len(assessments)} photos")

    # ---- 4B
    job.stage("4B", "running", "Cross-check, validate & rank")
    slim_modes = [{k: m[k] for k in ("id", "title", "family", "applicable_parts", "detections", "visual_sufficiency", "severity_hint")}
                  for m in tree.get("modes", [])]
    raw = llm.json("stage4b_validate_rank", prompts.validate(model, goal, slim_modes, tree.get("compounds", []), assessments, notes),
                   system=prompts.SYSTEM).data
    report = normalize_report(raw if isinstance(raw, dict) else {}, tree, goal, [t["file"] for t in unique])
    for m in report["validated_failure_modes"]:
        job.emit("ranked", mode={k: m[k] for k in ("priority_rank", "failure_mode_id", "failure_mode_title", "status", "severity", "time_to_failure_estimate", "part_id")})
    files.write(ws, rid, "inspection_report", report)
    hist = files.read(ws, rid, "runs_history", []) or []
    hist.append({"run_id": report["run_id"], "at": report["generated_at"], "prompt": goal, "counts": report["counts"]})
    files.write(ws, rid, "runs_history", hist)
    refresh_counts(ws, rid)
    job.stage("4B", "done", f"{report['counts']['confirmed']} confirmed · {report['counts']['suspected']} suspected")

    # ---- 4C
    job.stage("4C", "running", "Ground evidence on the photos")
    evidenced = [m for m in report["validated_failure_modes"] if m["status"] in ("confirmed", "suspected") and m["evidence_photos"]][:10]
    ann_dir = files.sub(ws, rid, "annotated")

    def ground_one(m: dict) -> dict:
        photos = m["evidence_photos"][:2]
        res = llm.json("stage4c_ground", prompts.ground(model, m, photos), parts=[llm_image(photo_dir / p) for p in photos], system=prompts.SYSTEM)
        d = res.data if isinstance(res.data, dict) else {}
        out = []
        for ap in _list(d.get("annotated_photos")):
            if not isinstance(ap, dict) or ap.get("photo") not in photos:
                continue
            callouts = []
            for c in _list(ap.get("callouts"))[:3]:
                bb = c.get("bbox") if isinstance(c, dict) else None
                if isinstance(bb, list) and len(bb) == 4:
                    try:
                        bb = [max(0, min(1000, int(v))) for v in bb]
                    except (TypeError, ValueError):
                        continue
                    callouts.append({"bbox": bb, "shape": _s(c.get("shape"), "box"), "label": _s(c.get("label"))[:38],
                                     "detail": _s(c.get("detail")), "color_role": _s(c.get("color_role"), m["severity"])})
            name = f"{m['priority_rank']:02d}_{re.sub(r'[^A-Za-z0-9-]', '', m['failure_mode_id'])}_{Path(ap['photo']).stem}.jpg"
            role = m["severity"] if m["severity"] in ("critical", "high", "medium", "low") else "high"
            render_annotated_photo(src_path=photo_dir / ap["photo"], dst_path=ann_dir / name,
                                   header_badge=f"#{m['priority_rank']} {m['failure_mode_id']} · {m['status'].upper()}",
                                   header_title=m["failure_mode_title"], header_color_role=role,
                                   caption=_s(ap.get("caption")), callouts=callouts)
            out.append({"photo": ap["photo"], "annotated_path": f"annotated/{name}", "caption": _s(ap.get("caption")), "callouts": callouts})
        return {"priority_rank": m["priority_rank"], "failure_mode_id": m["failure_mode_id"], "annotated_photos": out}

    entries = []
    with ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(ground_one, m): m for m in evidenced}
        for f in as_completed(futs):
            m = futs[f]
            try:
                e = f.result()
            except Exception as ex:
                job.log(f"{m['failure_mode_id']}: grounding failed: {ex}", level="warn")
                continue
            entries.append(e)
            for ap in e["annotated_photos"]:
                job.emit("annotated", failure_mode_id=e["failure_mode_id"], priority_rank=e["priority_rank"],
                         path=ap["annotated_path"], caption=ap["caption"])
    entries.sort(key=lambda e: e["priority_rank"])
    files.write(ws, rid, "photo_annotations", {"entries": entries})
    job.stage("4C", "done", f"{sum(len(e['annotated_photos']) for e in entries)} annotated photos")

    # ---- forecast
    job.stage("5", "running", "Forecast & design feedback")
    run_forecast(job, ws, rid, llm, report, as_built)
    job.stage("5", "done")
    job.emit("done", summary=report["executive_summary"][:300])


def run_forecast(job: Job | None, ws: str, rid: str, llm: Any, report: dict, as_built: dict) -> dict:
    robot = store.get_robot(ws, rid)
    active = [{k: m[k] for k in ("failure_mode_id", "failure_mode_title", "part_id", "status", "severity", "ttf_bucket",
                                 "ttf_hours_min", "time_to_failure_estimate", "summary", "recommended_action")}
              for m in report["validated_failure_modes"] if m["status"] in ("confirmed", "suspected")]
    raw = llm.json("stage5_forecast", prompts.forecast(robot["model"], active, (as_built or {}).get("notes", [])[:20]), system=prompts.SYSTEM).data
    raw = raw if isinstance(raw, dict) else {}
    fc = {
        "maintenance": [{"when": _s(m.get("when"), "weekly"), "action": _s(m.get("action")), "modes": _list(m.get("modes"))}
                        for m in _list(raw.get("maintenance")) if isinstance(m, dict)],
        "design_feedback": [{"fix": _s(d.get("fix")), "why": _s(d.get("why")), "modes": _list(d.get("modes"))}
                            for d in _list(raw.get("design_feedback")) if isinstance(d, dict)],
        "consequences": raw.get("consequences") if isinstance(raw.get("consequences"), dict) else {},
        "generated_at": now(),
    }
    files.write(ws, rid, "forecast", fc)
    if job:
        for d in fc["design_feedback"]:
            job.emit("design", item=d)
    return fc


# ====================================================================== 6. DEBUG (synchronous)
def debug_turn(ws: str, rid: str, llm: Any, report_text: str, session_id: str | None, evidence: str,
               photo: Path | None) -> dict:
    robot = store.get_robot(ws, rid)
    manifest = files.read(ws, rid, "manifest", {})
    tree = files.read(ws, rid, "failure_tree", {})
    report = files.read(ws, rid, "inspection_report", {}) or {}
    sessions = files.read(ws, rid, "debug_sessions", []) or []
    sess = next((s for s in sessions if s["id"] == session_id), None)
    if not sess:
        sess = {"id": datetime.now(timezone.utc).strftime("dbg-%Y%m%d-%H%M%S"), "created_at": now(), "report": report_text, "turns": []}
        sessions.append(sess)
    slim_manifest = {"summary": manifest.get("summary"), "parts": compact_catalog(manifest), "subsystems": manifest.get("subsystems")}
    slim_tree = [{k: m[k] for k in ("id", "title", "family", "mechanism", "detections")} for m in tree.get("modes", [])]
    slim_report = [{k: m[k] for k in ("failure_mode_id", "failure_mode_title", "status", "part_id", "summary")}
                   for m in report.get("validated_failure_modes", []) if m["status"] in ("confirmed", "suspected")]
    prior = [{"user": t["user"], "verdict": t["result"].get("verdict"), "stage": t["result"].get("stage"),
              "top": (t["result"].get("ranked_hypotheses") or [{}])[0]} for t in sess["turns"]]
    parts = [llm_image(photo)] if photo else []
    res = llm.json("stage6_debug", prompts.debug(robot["model"], rid, slim_manifest, {"modes": slim_tree}, {"active": slim_report},
                                                sess["report"], prior, evidence + (f" (photo attached: {photo.name})" if photo else "")),
                   parts=parts, system=prompts.SYSTEM)
    d = res.data if isinstance(res.data, dict) else {}
    result = {"stage": _s(d.get("stage"), "L1"), "observations": _list(d.get("observations")),
              "ranked_hypotheses": [h for h in _list(d.get("ranked_hypotheses")) if isinstance(h, dict)],
              "evidence_requests": [e for e in _list(d.get("evidence_requests")) if isinstance(e, dict)],
              "recommended_fix": _s(d.get("recommended_fix")), "verdict": _s(d.get("verdict"), "need_more_evidence"),
              "safety": _s(d.get("safety"))}
    sess["turns"].append({"at": now(), "user": evidence or report_text, "photo": photo.name if photo else None, "result": result})
    files.write(ws, rid, "debug_sessions", sessions)
    return sess
