from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True))  # nearest .env walking up from cwd (repo root locally)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from .routers import dashboard, debug, devices, diagnose, failure_map, integrations, onboarding, reports, robots, settings, sync  # noqa: E402

app = FastAPI(title="Morpheus API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (settings, robots, onboarding, devices, sync, failure_map, diagnose, dashboard, debug, reports, integrations):
    app.include_router(r.router)


@app.get("/health")
def health() -> dict:
    return {"ok": True}
