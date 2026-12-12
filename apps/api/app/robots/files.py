"""On-disk artifact bundle per robot (the fixed JSON contracts from prompts/AGENT_PIPELINE.md).

    DATA_DIR/robots/<workspace>/<robot_id>/
        robot_manifest.json   failure_tree.json   image_tags.json   as_built.json
        shotlist.json         inspection_report.json               photo_annotations.json
        forecast.json         debug_sessions.json runs_history.json
        photos/  annotated/  docs/  incidents/
"""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

from ..store import DATA_DIR

ROOT = DATA_DIR / "robots"
_LOCK = threading.Lock()

ARTIFACTS = {
    "manifest": "robot_manifest.json",
    "failure_tree": "failure_tree.json",
    "image_tags": "image_tags.json",
    "as_built": "as_built.json",
    "shotlist": "shotlist.json",
    "inspection_report": "inspection_report.json",
    "photo_annotations": "photo_annotations.json",
    "forecast": "forecast.json",
    "debug_sessions": "debug_sessions.json",
    "runs_history": "runs_history.json",
}

DOC_EXT = {".pdf", ".md", ".txt", ".rst", ".html", ".htm", ".yaml", ".yml", ".json", ".csv"}
CAD_EXT = {".urdf", ".xacro", ".sdf", ".mjcf", ".stl", ".step", ".stp", ".obj", ".dae", ".glb", ".gltf", ".3mf", ".f3d"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "build", "dist", ".cache"}


def robot_dir(ws: str, robot_id: str) -> Path:
    d = ROOT / ws / robot_id
    d.mkdir(parents=True, exist_ok=True)
    return d


def sub(ws: str, robot_id: str, name: str) -> Path:
    d = robot_dir(ws, robot_id) / name
    d.mkdir(parents=True, exist_ok=True)
    return d


def read(ws: str, robot_id: str, key: str, default: Any = None) -> Any:
    p = robot_dir(ws, robot_id) / ARTIFACTS[key]
    if not p.exists():
        return default
    with _LOCK:
        return json.loads(p.read_text(encoding="utf-8"))


def write(ws: str, robot_id: str, key: str, data: Any) -> None:
    p = robot_dir(ws, robot_id) / ARTIFACTS[key]
    tmp = p.with_suffix(".tmp")
    with _LOCK:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)


def safe_join(base: Path, rel: str) -> Path | None:
    """Resolve `rel` under `base`, refusing anything that escapes it."""
    try:
        base = base.resolve()
        p = (base / rel).resolve()
        p.relative_to(base)
        return p
    except (ValueError, OSError):
        return None


def local_folders_allowed() -> bool:
    flag = os.getenv("ALLOW_LOCAL_FOLDERS")
    if flag is not None:
        return flag.lower() in ("1", "true", "yes")
    # Default: allowed when running locally, off on hosted deploys (Railway sets RAILWAY_ENVIRONMENT).
    return not os.getenv("RAILWAY_ENVIRONMENT")


def scan_folder(folder: Path, max_files: int = 4000) -> dict[str, list[Path]]:
    """Walk a docs/CAD folder and bucket what's in it."""
    out: dict[str, list[Path]] = {"docs": [], "cad": [], "images": [], "urdf": []}
    n = 0
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in names:
            n += 1
            if n > max_files:
                return out
            p = Path(root) / name
            ext = p.suffix.lower()
            if ext in (".urdf", ".xacro") or (ext == ".xml" and "urdf" in name.lower()):
                out["urdf"].append(p)
                out["cad"].append(p)
            elif ext in CAD_EXT:
                out["cad"].append(p)
            elif ext in DOC_EXT:
                out["docs"].append(p)
            elif ext in IMG_EXT:
                out["images"].append(p)
    return out


def doc_text(p: Path, max_chars: int = 12000) -> str:
    """Plain text from a doc. PDFs via pypdf (first ~20 pages)."""
    try:
        if p.suffix.lower() == ".pdf":
            from pypdf import PdfReader
            r = PdfReader(str(p))
            chunks = []
            for page in r.pages[:20]:
                chunks.append(page.extract_text() or "")
                if sum(len(c) for c in chunks) > max_chars:
                    break
            return "\n".join(chunks)[:max_chars]
        return p.read_text(encoding="utf-8", errors="ignore")[:max_chars]
    except Exception as e:
        return f"[could not read {p.name}: {e}]"
