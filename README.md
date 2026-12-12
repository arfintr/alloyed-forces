# Alloyed Forces

Upload photos of your robot + its model name → get an **interactive 3D digital twin**, a **map of every component**, and an **exhaustive failure-mode tree** that powers live debugging. Push all of it to platforms like **Alloy** and **Antioch** as one self-contained artifact.

> Status: **skeleton**. Every feature has a stub end-to-end (API route → service → UI page) that returns placeholder data, so workstreams can be built in parallel. Grep for `WORKSTREAM:` and `TODO` to find open work.

## Flow

```
Onboarding (photos + model name)
   └─► Component mapping ─► Device (+ 3D twin under /devices)
           └─► Failure map (failure-mode tree per component)
                  ├─► Real-sync telemetry ─► Diagnose from syncs ─► Dashboard (top-N problems)
                  ├─► "I have this problem" (debug) ─► Diagnosis
                  └─► Reports (over time + across fleet)
   TwinArtifact (device + failure map + latest diagnosis) ─► Alloy (MCP) / Antioch
```

## Morpheus: the working agent pipeline (`/robots`)

The Next.js app's **Fleet → Add robot** flow is the working version of the demo flow (`viewer/flow-v4.html`), built on
the robot-agnostic prompt pack in [`prompts/agent_pipeline_prompts.yaml`](prompts/agent_pipeline_prompts.yaml). Each step is a
real Gemini agent stage running as a background job whose events stream into the UI:

| Step | What runs (API `apps/api/app/robots/pipeline.py`) |
|---|---|
| 1. Onboarding | Scan a local docs/CAD folder (URDF → real 3D twin, STL/STEP, PDFs, renders) and uploaded docs · **research agent** with Google Search (CAD repos, datasheets, BOM, known issues) · parts catalog · **parallel part-research agents** · FMEA failure tree (1B) |
| 2. Real-Sync (red pill) | Upload photos → dedupe + parallel part tagging (2C) · as-built wiring/add-ons (2A) · missing-photo plan (2B) |
| 3. Failure Map | Radial tree coloured by the latest inspection; selecting a mode flashes its links on the URDF twin |
| 4. Diagnose | Parallel per-photo inspection (4A) · cross-image validation + severity/TTF ranking (4B) · boxed evidence photos (4C) |
| 5. Forecast | Hours-to-failure timeline, maintenance plan and design feedback |
| 6. I have this problem | L0→L3 live debug turns · **incident MCAP** (robot, tree, findings, evidence, conversation, telemetry) pushed to Alloy |
| 7. Fleet & Alloy | Push the whole robot bundle + snapshot MCAP to Alloy Storage |

**Keys are entered in the app** (Settings & keys): Gemini, Alloy and Antioch keys are verified on save, stored per workspace in
the API's local database under `DATA_DIR` (git-ignored), and only shown masked. Nothing is read from the repo.

Run it locally (two terminals, or the `morpheus-api` / `morpheus-web` entries in `.claude/launch.json`):

```bash
cd apps/api && uv venv --python 3.12 .venv && uv pip install --python .venv -r requirements.txt
apps/api/.venv/Scripts/python -m uvicorn app.main:app --app-dir apps/api --port 8000   # from the repo root
npm install && npm run dev:web                                                          # → http://localhost:3000/robots
```

`apps/api/tests/test_robots.py` runs the whole pipeline offline with a fake Gemini (onboard from the SO-101 CAD folder,
real photos, diagnose, debug, MCAP read back with the official reader).

## Repo layout

```
apps/
  api/   FastAPI (Python): models, services, integrations, routers
  web/   Next.js + react-three-fiber: pages for each feature
docs/
  ARCHITECTURE.md   data model, API surface, design decisions
  DEPLOY.md         Railway deployment
CONTRIBUTING.md     workstreams + how to pick one up
```

## Quick start

```bash
cp .env.example .env            # fill in keys (never commit .env)

# API  → http://localhost:8000  (docs at /docs)
cd apps/api                      # Python 3.12 exactly (alloy-sdk does not install on 3.11/3.13)
uv venv --python 3.12 .venv     # or: py -3.12 -m venv .venv
.venv/Scripts/activate          # Windows; use `source .venv/bin/activate` on macOS/Linux
uv pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
pytest -q

# Web  → http://localhost:3000   (proxies /api/* to the API above)
npm install                     # from repo root
npm run dev:web
```

There are no accounts. Each browser gets a private **workspace**, which you can share with a link from Settings. Users add their own Alloy API key in **Settings**.

Deploying: see [docs/DEPLOY.md](docs/DEPLOY.md) (Railway, one service plus a volume; root `Dockerfile`).

## SO-101 Visual Failure-Mode Harness & 3D Explorer

This repo also includes the working SO-101 follower failure-mode tree, real robot photo set, prompt-driven parallel inspection harness, annotated IRL photos, and interactive 3D viewers:

- **CAD + Cable/Component Viewer:** `viewer/index.html`
- **3D Failure Mode Explorer (with cables, severity/TTF heatmaps & annotated IRL photos):** `viewer/failures.html`
- **Sortable Inspection Reports:** `reports/latest_report.html`, `reports/latest_summary.md`, `reports/latest_report.json`
- **Failure Mode Tree & As-Built Docs:** `docs/failure_tree.html`, `docs/FAILURE_MODE_TREE.md`, `docs/ROBOT_AS_BUILT.md`, `docs/PARTS_CATALOG.md`, `docs/DIAGNOSTIC_PROMPTS.md`
- **Parallel Inspection & IRL Annotation Harness:** `harness/` (`failure_tree_parser.py`, `workflow.py`, `run_harness.py`, `annotate_workflow.py`, `render_annotations.py`, `report_builder.py`)

```bash
# Clone with SO-ARM100 URDF/STL CAD submodule
git clone --recurse-submodules https://github.com/arfintr/alloyed-forces.git

# Launch the 3D CAD viewer & 3D Failure Mode Explorer
python viewer/serve.py 8765
# → http://127.0.0.1:8765/viewer/
# → http://127.0.0.1:8765/viewer/failures.html
```
