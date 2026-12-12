"""End-to-end pipeline test with a fake Gemini that answers by task (no network, no keys).

Drives the real routes: onboard from the SO-101 CAD folder in this repo -> upload real photos
-> diagnose -> live debug -> incident MCAP. Checks the artifacts and the streamed events.
"""
import io
import json
import time
from pathlib import Path

import pytest
from mcap.reader import make_reader
from PIL import Image

from app import llm as llm_mod
from app.llm import LLMResult

from conftest import new_client

REPO = Path(__file__).resolve().parents[3]
SO101 = REPO / "data" / "SO-ARM100" / "Simulation" / "SO101"
PHOTOS = REPO / "docs" / "robot real images"


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def json(self, task, prompt, *, parts=None, system=None, search=False, retries=2):
        self.calls.append(task)
        if task == "stage1a_research":
            return LLMResult({"summary": "Open-source 6-DOF arm.", "robot_type": "arm",
                              "sources": [{"title": "SO-ARM100 repo", "url": "https://github.com/TheRobotStudio/SO-ARM100", "kind": "repo"}],
                              "key_facts": ["STS3215 servos"], "known_issues": ["camera USB drops"]},
                             sources=[{"title": "LeRobot docs", "url": "https://huggingface.co/docs/lerobot/so101"}])
        if task == "stage1a_manifest":
            return LLMResult({"summary": "SO-101 follower arm", "robot_type": "arm",
                              "subsystems": [{"id": "J1", "name": "Shoulder", "parts": ["P1", "M1"]}],
                              "parts_catalog": [
                                  {"id": "P1", "name": "Base", "category": "structural", "urdf_link": "base"},
                                  {"id": "M1", "name": "Shoulder pan servo", "category": "actuator", "part_number": "STS3215"},
                                  {"id": "E1", "name": "Bus servo adapter", "category": "electronics"},
                                  {"id": "C1", "name": "Wrist camera", "category": "sensor"},
                                  {"id": "F1", "name": "Horn screws", "category": "fastener"}]})
        if task == "stage1a_part_research":
            return LLMResult({"parts": [{"id": "M1", "summary": "12V serial bus servo", "specs": {"torque": "19.5 kg·cm"},
                                         "known_issues": ["overheats on long holds"],
                                         "sources": [{"title": "Feetech", "url": "https://example.com/sts3215"}]}]})
        if task == "stage1b_failure_tree":
            return LLMResult({"modes": [
                {"id": "M-1", "title": "Servo overheat", "family": "actuator", "applicable_parts": ["M1"], "detections": ["D-TEL"],
                 "visual_sufficiency": "none", "severity_hint": 7},
                {"id": "E2-1", "title": "Camera USB fault", "family": "electronics", "applicable_parts": ["C1"], "detections": ["D-VIS"],
                 "visual_sufficiency": "confirm", "severity_hint": 8},
                {"id": "F1-1", "title": "Horn screws back out", "family": "fastener", "applicable_parts": ["F1", "BOGUS"],
                 "detections": ["D-MAN"], "visual_sufficiency": "suspect"}],
                "compounds": [{"id": "C-1", "title": "Joint loss", "referenced_modes": ["M-1", "F1-1", "NOPE"], "why": "x"}]})
        if task == "stage2c_tag_photo":
            return LLMResult({"view": "side", "parts": [{"id": "C1", "visibility": "full", "confidence": "high"},
                                                        {"id": "ZZ", "visibility": "full"}], "observations": ["cable loose"]})
        if task == "stage2a_as_built":
            return LLMResult({"wires": [{"name": "Camera USB", "from": "C1", "to": "host", "status": "verified"}],
                              "components": [{"name": "Clamp", "attached_to": "P1", "in_stock_cad": False}],
                              "notes": [{"category": "issue", "text": "USB unclipped", "parts": ["C1"]}]})
        if task == "stage2b_shotlist":
            return LLMResult({"batches": [{"id": "A", "title": "Rest pose", "shots": [{"id": "A1", "title": "Back of base", "why": "PSU",
                                                                                        "closes_modes": ["E2-1"]}]}]})
        if task == "stage4a_assess_image":
            return LLMResult({"findings": [{"failure_mode_id": "E2-1", "part_id": "C1", "status": "confirmed", "severity": "critical"}]})
        if task == "stage4b_validate_rank":
            first = sorted(p.name for p in PHOTOS.glob("*.jpg"))[0]
            return LLMResult({"executive_summary": "Camera USB is unclipped.", "validated_failure_modes": [
                {"failure_mode_id": "E2-1", "part_id": "C1", "status": "confirmed", "severity": "critical", "severity_score": 9,
                 "likelihood_score": 9, "ttf_bucket": "immediate", "ttf_hours_min": 0.5, "evidence_photos": [first, "not-a-photo.jpg"],
                 "summary": "Unclipped USB", "recommended_action": "Clip it"},
                {"failure_mode_id": "F1-1", "status": "suspected", "severity": "high", "ttf_bucket": "short_term"}]})
        if task == "stage4c_ground":
            first = sorted(p.name for p in PHOTOS.glob("*.jpg"))[0]
            return LLMResult({"annotated_photos": [{"photo": first, "caption": "USB rubs the slot",
                                                    "callouts": [{"bbox": [100, 100, 400, 500], "label": "USB", "color_role": "critical"}]}]})
        if task == "stage5_forecast":
            return LLMResult({"maintenance": [{"when": "today", "action": "Clip the USB", "modes": ["E2-1"]}],
                              "design_feedback": [{"fix": "Cable clip", "why": "USB fails", "modes": ["E2-1"]}],
                              "consequences": {"E2-1": "Camera drops out"}})
        if task == "stage6_debug":
            return LLMResult({"stage": "L2", "observations": ["drops on elbow flex"],
                              "ranked_hypotheses": [{"failure_mode_id": "E2-1", "title": "Camera USB fault", "confidence": "high"}],
                              "evidence_requests": [{"kind": "photo", "ask": "Photo of the USB at the elbow"}], "verdict": "suspected"})
        raise AssertionError(f"unexpected task {task}")


@pytest.fixture
def fake(monkeypatch):
    f = FakeLLM()
    monkeypatch.setattr(llm_mod, "make_llm", lambda settings: f)
    return f


def wait(c, rid, job_id, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/robots/{rid}/jobs/{job_id}").json()
        if j["status"] != "running":
            assert j["status"] == "done", j.get("error")
            return c.get(f"/robots/{rid}/jobs/{job_id}").json()
        time.sleep(0.1)
    raise AssertionError("job timed out")


def small_jpeg(src: Path) -> bytes:
    im = Image.open(src).convert("RGB")
    im.thumbnail((640, 640))
    buf = io.BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


def test_requires_gemini_key():
    c = new_client()
    r = c.post("/robots", data={"model": "SO-101"})
    assert r.status_code == 400 and "Gemini" in r.json()["detail"]


def test_full_flow(fake):
    c = new_client()
    r = c.post("/robots", data={"model": "SO-101 Follower", "name": "Lab Arm #1", "docs_folder": str(SO101)})
    assert r.status_code == 200, r.text
    rid, job_id = r.json()["robot"]["id"], r.json()["job_id"]
    j = wait(c, rid, job_id)
    kinds = {e["type"] for e in j["events"]}
    assert {"file", "source", "part", "part_research", "mode", "compound", "done"} <= kinds
    assert any(e["type"] == "file" and e["kind"] == "urdf" for e in j["events"])

    robot = c.get(f"/robots/{rid}").json()
    assert robot["status"] == "ready" and robot["urdf"].endswith(".urdf")
    manifest = c.get(f"/robots/{rid}/artifacts/manifest").json()
    assert manifest["cad"]["urdf"]["links"] and len(manifest["sources"]) == 2
    assert next(p for p in manifest["parts_catalog"] if p["id"] == "M1")["research"]["specs"]["torque"]
    tree = c.get(f"/robots/{rid}/artifacts/failure_tree").json()
    assert next(m for m in tree["modes"] if m["id"] == "F1-1")["applicable_parts"] == ["F1"]   # bogus id dropped
    assert tree["compounds"][0]["referenced_modes"] == ["M-1", "F1-1"]
    # URDF is served from the docs folder, and nothing escapes it
    assert c.get(f"/robots/{rid}/file/folder/{robot['urdf']}").status_code == 200
    assert c.get(f"/robots/{rid}/file/folder/../../README.md").status_code == 404

    # real-sync with real photos (two identical uploads -> one is a duplicate)
    photos = sorted(PHOTOS.glob("*.jpg"))[:3]
    payload = [("photos", (p.name, small_jpeg(p), "image/jpeg")) for p in photos]
    payload.append(("photos", ("copy_" + photos[0].name, small_jpeg(photos[0]), "image/jpeg")))
    r = c.post(f"/robots/{rid}/photos", files=payload)
    assert r.status_code == 200, r.text
    j = wait(c, rid, r.json()["job_id"])
    tags = c.get(f"/robots/{rid}/artifacts/image_tags").json()["photos"]
    assert len(tags) == 4 and sum(1 for t in tags if t.get("duplicate_of")) >= 1
    assert all(set(t["parts"]) <= {"C1"} for t in tags)                                        # unknown part ids dropped
    assert c.get(f"/robots/{rid}/artifacts/shotlist").json()["batches"][0]["shots"][0]["id"] == "A1"
    assert c.get(f"/robots/{rid}").json()["phase"] == "real"

    # diagnose
    r = c.post(f"/robots/{rid}/diagnose", json={"prompt": "full inspection"})
    j = wait(c, rid, r.json()["job_id"])
    report = c.get(f"/robots/{rid}/artifacts/inspection_report").json()
    ids = [m["failure_mode_id"] for m in report["validated_failure_modes"]]
    assert ids[0] == "E2-1" and set(ids) == {"E2-1", "F1-1", "M-1"}                          # every mode accounted for
    top = report["validated_failure_modes"][0]
    assert top["risk_score"] == 81 and top["evidence_photos"] == [photos[0].name]
    ann = c.get(f"/robots/{rid}/artifacts/photo_annotations").json()["entries"]
    path = ann[0]["annotated_photos"][0]["annotated_path"]
    assert c.get(f"/robots/{rid}/file/{path}").status_code == 200
    assert c.get(f"/robots/{rid}/artifacts/forecast").json()["maintenance"][0]["when"] == "today"
    assert c.get(f"/robots/{rid}").json()["counts"]["confirmed"] == 1

    # live debug, two turns in one session
    r = c.post(f"/robots/{rid}/debug", data={"report": "camera disconnects when the arm moves"})
    sess = r.json()
    r = c.post(f"/robots/{rid}/debug", data={"session_id": sess["id"], "evidence": "happens at the elbow"})
    assert len(r.json()["turns"]) == 2

    # incident MCAP (push without an Alloy key reports the error but still builds the file)
    r = c.post(f"/robots/{rid}/incidents", json={"session_id": sess["id"], "push": True})
    inc = r.json()
    assert "Alloy API key" in inc["alloy_error"]
    raw = c.get(inc["download"]).content
    topics = {}
    for schema, channel, message in make_reader(io.BytesIO(raw)).iter_messages():
        topics.setdefault(channel.topic, []).append(json.loads(message.data))
    assert topics["/debug/turns"][1]["turn"] == 2
    assert topics["/inspection/findings"][0]["risk_score"] == 81
    assert schema.encoding == "jsonschema"

    # job conflict guard
    assert c.get("/robots").json()[0]["id"] == rid
