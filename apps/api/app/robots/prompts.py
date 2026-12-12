"""Stage prompts, adapted from prompts/agent_pipeline_prompts.yaml (the robot-agnostic prompt pack).

Every prompt asks for one strict JSON shape; pipeline.py normalizes the result so the UI can
rely on field names even when the model drifts.
"""
from __future__ import annotations

import json
from typing import Any

SYSTEM = (
    "You are part of Morpheus, a robot reliability system. You work for robotics engineers. "
    "Be concrete and specific to the robot in question. Never invent part numbers, register addresses, "
    "URLs or specs: if you are not sure, say so or leave the field empty. Output strict JSON only."
)

DETECTION_MODALITIES = {
    "D-TEL": "actuator/controller telemetry",
    "D-BUS": "comms / bus scan",
    "D-VIS": "camera / photo inspection",
    "D-MAN": "manual visual / physical inspection",
    "D-THERM": "thermal measurement",
    "D-ACOU": "audio / vibration",
    "D-ELEC": "electrical measurement",
    "D-HOST": "host OS / USB logs",
    "D-PROC": "procedural check",
}


def j(x: Any, limit: int = 60000) -> str:
    s = json.dumps(x, ensure_ascii=False, separators=(",", ":"))
    return s if len(s) <= limit else s[:limit] + "…(truncated)"


# ---------------------------------------------------------------- Stage 1A — research + manifest
def research(model: str, have_local: str) -> str:
    return f"""Research the robot "{model}" for onboarding into a reliability system.
{have_local}
Find, using web search:
1. The official or most-used open CAD / URDF / MJCF / STEP / STL repositories (give exact URLs you actually found).
2. Datasheets / spec pages for its actuators, controller/driver boards, sensors, power supply.
3. The bill of materials or parts list, assembly guide, and known failure reports / common problems from owners.

Return JSON:
{{"summary": str,                      // 2-3 sentences: what this robot is, maker, DOF, typical use
  "robot_type": str,                   // arm | quadruped | humanoid | mobile_base | drone | gantry | other
  "sources": [{{"title": str, "url": str, "kind": "repo"|"cad"|"datasheet"|"docs"|"bom"|"forum"|"other", "why": str}}],
  "key_facts": [str],                  // concrete facts: actuator model, voltages, materials, controller, sensors
  "known_issues": [str]}}              // problems owners report, each one line, cite source title in brackets"""


def manifest(model: str, robot_id: str, local_docs: list[tuple[str, str]], urdf: dict | None, research_data: dict | None) -> str:
    docs_txt = "\n\n".join(f"### {name}\n{text}" for name, text in local_docs) or "(none provided)"
    return f"""Onboard robot model "{model}" (instance `{robot_id}`). Build its canonical parts catalog.

Research notes (from web search): {j(research_data or {}, 15000)}
URDF found locally: {j(urdf or {}, 8000)}
Local documentation excerpts:
{docs_txt[:60000]}

Build a uniquely-coded catalog covering every physical subsystem:
- Structural / mechanical parts `P1..Pn` (map to URDF link names when a URDF is given)
- Actuators / motors / servos `M1..Mn` in kinematic or bus order, with rated voltage/torque if known
- Electronics, compute, sensors & power `E1..En` (boards, PSU, cameras/sensors may use `C1..Cn`)
- Fasteners, couplings, cables & mounting hardware `F1..Fn`
Group parts into subsystems (joints or assemblies). Note the material/manufacturing baseline.

Return JSON:
{{"summary": str, "robot_type": str, "materials": str,
  "subsystems": [{{"id": str, "name": str, "parts": [str]}}],
  "parts_catalog": [{{"id": str, "name": str,
      "category": "structural"|"actuator"|"electronics"|"sensor"|"power"|"fastener"|"cable"|"other",
      "description": str, "material": str, "part_number": str, "urdf_link": str,
      "specs": {{"<name>": "<value with unit>"}}}}],
  "default_pose": str}}"""


def part_research(model: str, parts: list[dict]) -> str:
    return f"""For the robot "{model}", research these specific parts (search for each part number / name + the robot):
{j(parts, 8000)}

For EACH part return what an engineer needs to predict failures: key specs with units, the datasheet or product URL
you actually found, rated limits, and known failure modes / owner complaints.

Return JSON: {{"parts": [{{"id": str, "summary": str, "specs": {{"<name>": "<value>"}},
  "limits": [str], "known_issues": [str], "sources": [{{"title": str, "url": str}}]}}]}}"""


# ---------------------------------------------------------------- Stage 1B — failure tree
def failure_tree(model: str, manifest_data: dict) -> str:
    return f"""Construct an exhaustive FMEA failure-mode tree for "{model}".
Robot manifest (parts, subsystems, specs, researched known issues): {j(manifest_data, 50000)}
Detection modality codes: {j(DETECTION_MODALITIES)}

1. Part-specific leaf failure modes grouped by family: actuators `M-1..`, structural `P-1..`,
   electronics/power/bus `E1-1..` (E<family>-<n>), fasteners/mounting `F1-1..`. Aim for 18-35 modes that are
   genuinely relevant to THIS robot. Ground mechanisms in its real parts and specs. Include known issues from research.
2. Every mode gets detection modalities, `visual_sufficiency` ("confirm" | "suspect" | "none" — can a photo confirm it?),
   short `visual_cues` and `false_positive_warnings`.
3. Map modes to the parts they apply to (`applicable_parts` = part ids from the catalog).
4. Build compound / system failure modes `C-1..C-k` (5-10) citing exact leaf ids in `referenced_modes`.

Return JSON:
{{"modes": [{{"id": str, "title": str, "family": "actuator"|"structural"|"electronics"|"fastener",
    "mechanism": str, "applicable_parts": [str], "detections": [str], "visual_sufficiency": str,
    "visual_cues": str, "false_positive_warnings": str, "severity_hint": int}}],
  "compounds": [{{"id": str, "title": str, "referenced_modes": [str], "why": str}}]}}"""


# ---------------------------------------------------------------- Stage 2 — real-sync
def tag_photo(model: str, catalog: list[dict], filename: str) -> str:
    return f"""Inspect this photo `{filename}` of the robot "{model}".
Canonical parts catalog: {j(catalog, 12000)}
1. Tag every catalog part actually visible (never guess occluded parts) with visibility and confidence.
2. Record the camera view, robot pose hint, visible fasteners, wiring runs, materials, and objective observations
   (wear, damage, add-ons not in stock CAD, cable routing, mounting).
3. Rate photo quality for inspection.

Return JSON: {{"view": str, "pose_hint": str,
  "parts": [{{"id": str, "visibility": "full"|"partial"|"edge", "confidence": "high"|"medium"|"low"}}],
  "wiring": [str], "fasteners": [str], "materials": [str], "observations": [str],
  "quality": "good"|"usable"|"poor"}}"""


def as_built(model: str, catalog: list[dict], tags: list[dict]) -> str:
    return f"""Compare the real photos of "{model}" (tags below, plus the attached overview photos) against its stock parts catalog.
Parts catalog: {j(catalog, 12000)}
Photo tags: {j(tags, 30000)}
1. Trace every visible cable/harness run (power, bus, sensor/USB data) from where to where, and mark each
   `verified` (clearly seen), `inferred`, or `unverified`.
2. List real-world add-ons or deviations not in stock CAD (mounted cameras, boards, clamps, adhesive/putty, covers...).
3. Record concrete as-built notes: manufacturing cues, fastener inventory, mounting stability, hazards.

Return JSON: {{"wires": [{{"name": str, "from": str, "to": str, "route": str, "status": str, "evidence_photos": [str]}}],
  "components": [{{"name": str, "kind": str, "attached_to": str, "evidence_photos": [str], "in_stock_cad": bool}}],
  "notes": [{{"category": "note"|"wiring"|"component"|"issue"|"verify", "text": str, "parts": [str]}}]}}"""


def shotlist(model: str, catalog: list[dict], tags: list[dict], modes: list[dict], as_built_data: dict) -> str:
    return f"""Audit photo coverage for "{model}" and plan the missing photos.
Parts catalog: {j(catalog, 10000)}
Photo tags so far: {j(tags, 20000)}
Visually checkable failure modes: {j(modes, 15000)}
As-built notes: {j(as_built_data, 8000)}
1. Identify unphotographed or occluded critical parts, connectors, boards, fastener bores, mounting points and
   high-stress surfaces that need a closer or raking-light look to confirm or rule out a failure mode.
2. Group missing shots into the fewest pose batches so the operator only moves the robot once per batch.
3. Each shot: what to photograph, why (which failure modes it settles), parts to frame, practical tips.
Keep it short: at most 4 batches and 12 shots total, most valuable first.

Return JSON: {{"batches": [{{"id": str, "title": str, "pose": str,
  "shots": [{{"id": str, "title": str, "why": str, "highlight": [str], "closes_modes": [str], "tips": str}}]}}]}}"""


# ---------------------------------------------------------------- Stage 4 — diagnose
def assess(model: str, filename: str, goal: str, tag: dict, modes: list[dict], notes: list[dict]) -> str:
    return f"""Inspect photo `{filename}` of "{model}" for the user goal: "{goal}".
Photo tags: {j(tag, 4000)}
As-built notes: {j(notes, 4000)}
Applicable failure modes: {j(modes, 20000)}
Rules:
- Inspect every fully/partly visible part, cable, connector and fastener.
- Separate genuine defects/hazards from normal manufacturing marks, seams, shadows and glare.
- Never infer a fault from absence of evidence.
- One finding per (failure mode, part) you can actually judge from THIS photo.

Return JSON: {{"image": str, "parts_inspected": [str], "image_quality_notes": str,
  "findings": [{{"failure_mode_id": str, "part_id": str, "status": "confirmed"|"suspected"|"inconclusive"|"not_detected",
    "severity": "critical"|"high"|"medium"|"low", "confidence": "high"|"medium"|"low", "location_in_image": str,
    "visual_evidence": str, "false_positive_checks": str, "ttf_hint": str, "recommended_action": str}}]}}"""


def validate(model: str, goal: str, modes: list[dict], compounds: list[dict], assessments: list[dict], notes: list[dict]) -> str:
    return f"""Reconcile all parallel photo assessments of "{model}" (goal: "{goal}").
Failure tree modes: {j(modes, 25000)}
Compound modes: {j(compounds, 6000)}
Raw per-photo assessments: {j(assessments, 60000)}
As-built notes: {j(notes, 6000)}
1. Deduplicate by (failure_mode_id, affected parts). Filter single-angle false positives (explain each).
2. Account for EVERY failure mode in the tree: modes with no visual evidence are "inconclusive" with the exact
   telemetry / capture step that would settle them; modes visibly fine are "not_detected".
3. Score every entry: severity (critical|high|medium|low), severity_score 1-10, likelihood_score 1-10,
   ttf_bucket (immediate|short_term|medium_term|long_term|unknown), ttf_hours_min (operating hours, number),
   time_to_failure_estimate (short human text), ttf_rationale.
4. Roll active risks up into the compound modes.

Return JSON: {{"executive_summary": str,
  "validated_failure_modes": [{{"failure_mode_id": str, "failure_mode_title": str, "part_id": str, "part_name": str,
     "status": str, "confidence": str, "severity": str, "severity_score": int, "likelihood_score": int,
     "ttf_bucket": str, "ttf_hours_min": number, "time_to_failure_estimate": str, "ttf_rationale": str,
     "evidence_photos": [str], "summary": str, "recommended_action": str}}],
  "compound_rollups": [{{"compound_id": str, "title": str, "risk_level": "critical"|"high"|"medium"|"low", "why": str,
     "triggered_by": [str]}}],
  "false_positives_filtered": [{{"image": str, "failure_mode_id": str, "reason": str}}],
  "coverage_gaps": [str], "recommended_next_captures": [str]}}"""


def ground(model: str, mode: dict, photos: list[str]) -> str:
    return f"""Ground failure mode `{mode.get('failure_mode_id')}` ("{mode.get('failure_mode_title')}") on "{model}" in the
attached photo(s), in order: {photos}.
What was found: {mode.get('summary', '')}
For each photo, give 1-3 tight callouts boxing the exact evidence, with integer [ymin, xmin, ymax, xmax] on a 0..1000
scale of that image, a short label (<= 38 chars), a one-line detail, and a one-sentence caption for the photo.

Return JSON: {{"annotated_photos": [{{"photo": str, "caption": str,
  "callouts": [{{"bbox": [int, int, int, int], "shape": "box"|"circle", "label": str, "detail": str,
                 "color_role": "critical"|"high"|"medium"|"low"|"info"}}]}}]}}"""


def forecast(model: str, active: list[dict], notes: list[dict]) -> str:
    return f"""From this validated inspection of "{model}", write a predictive-maintenance plan and design feedback.
Active failure modes (with time to failure): {j(active, 30000)}
As-built notes: {j(notes, 6000)}
1. Maintenance actions, each one short imperative line, grouped by when: "today" (before next use), "weekly", "monthly".
2. Design feedback for the next hardware revision or the build guide: the change, why (what evidence), and which
   failure modes it prevents. 3-7 items, most impactful first.
3. For each active mode, one short plain-language consequence ("what happens if ignored").

Return JSON: {{"maintenance": [{{"when": "today"|"weekly"|"monthly", "action": str, "modes": [str]}}],
  "design_feedback": [{{"fix": str, "why": str, "modes": [str]}}],
  "consequences": {{"<failure_mode_id>": str}}}}"""


# ---------------------------------------------------------------- Stage 6 — live debug
def debug(model: str, robot_id: str, manifest_data: dict, tree: dict, report: dict, operator_report: str,
          prior: list[dict], new_evidence: str) -> str:
    return f"""You are the live field diagnostician for "{model}" (`{robot_id}`).
Robot manifest: {j(manifest_data, 15000)}
Failure mode tree: {j(tree, 20000)}
Latest validated inspection report: {j(report, 20000)}
Operator problem report: "{operator_report}"
Prior turns: {j(prior, 10000)}
Newly supplied evidence: {new_evidence or "(none)"}

Rules:
1. Ground every hypothesis in failure tree ids; cite known observations from the inspection report when relevant.
2. Never infer a fault from absence of evidence; name look-alike differentials to rule out.
3. Walk L0 (triage the symptom) -> L1 (fault pattern) -> L2 (localize subsystem) -> L3 (confirm / suspect).
4. If evidence can't confirm, request ONLY the single cheapest discriminating check (photo, short video, audio,
   thermal, bus/telemetry check) that best separates the top two hypotheses.
5. Keep the operator safe (power off before touching connectors or pinch zones).

Return JSON: {{"stage": "L0"|"L1"|"L2"|"L3", "observations": [str],
  "ranked_hypotheses": [{{"failure_mode_id": str, "title": str, "confidence": "high"|"medium"|"low", "why": str}}],
  "evidence_requests": [{{"kind": "photo"|"video"|"audio"|"thermal"|"telemetry"|"manual", "ask": str, "separates": [str]}}],
  "recommended_fix": str, "verdict": "confirmed"|"suspected"|"need_more_evidence", "safety": str}}"""
