"""Workspace settings: per-workspace API keys (never returned unmasked) and model choice.

Every key the app uses is entered here by the user and stored in this workspace's row of
the local SQLite DB (under DATA_DIR, git-ignored). Nothing is read from the repo.
"""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..integrations.registry import INTEGRATIONS
from ..llm import DEFAULT_MODEL, DEFAULT_RESEARCH_MODEL, Gemini, gemini_key
from ..models import mask_key
from ..store import store
from ..workspace import workspace

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsView(BaseModel):
    workspace_id: str
    alloy_api_key: str | None      # masked
    antioch_api_key: str | None    # masked
    gemini_api_key: str | None     # masked
    gemini_model: str
    gemini_research_model: str


class KeyUpdate(BaseModel):
    # "" clears the key; null leaves it unchanged
    alloy_api_key: str | None = Field(default=None, max_length=256)
    antioch_api_key: str | None = Field(default=None, max_length=256)
    gemini_api_key: str | None = Field(default=None, max_length=256)
    gemini_model: str | None = Field(default=None, max_length=80)
    gemini_research_model: str | None = Field(default=None, max_length=80)


def _view(ws: str) -> SettingsView:
    s = store.get_settings(ws)
    return SettingsView(workspace_id=ws, alloy_api_key=mask_key(s.alloy_api_key),
                        antioch_api_key=mask_key(s.antioch_api_key),
                        gemini_api_key=mask_key(s.gemini_api_key),
                        gemini_model=s.gemini_model or DEFAULT_MODEL,
                        gemini_research_model=s.gemini_research_model or DEFAULT_RESEARCH_MODEL)


@router.get("", response_model=SettingsView)
def read(ws: str = Depends(workspace)) -> SettingsView:
    return _view(ws)


async def _verify_gemini(key: str) -> None:
    def check() -> None:
        models = Gemini(key).list_models()
        if not models:
            raise RuntimeError("key works but no Gemini models are available to it")
    await asyncio.to_thread(check)


@router.put("", response_model=SettingsView)
async def update(body: KeyUpdate, ws: str = Depends(workspace)) -> SettingsView:
    s = store.get_settings(ws)
    for field, integ_name in (("alloy_api_key", "alloy"), ("antioch_api_key", "antioch"), ("gemini_api_key", "gemini")):
        new = getattr(body, field)
        if new is None:
            continue
        new = new.strip()
        if new:
            try:
                if integ_name == "gemini":
                    await _verify_gemini(new)
                else:
                    await INTEGRATIONS[integ_name].verify(new)
            except Exception as e:
                raise HTTPException(400, f"{integ_name} rejected this key: {type(e).__name__}: {e}")
        setattr(s, field, new or None)
    for field in ("gemini_model", "gemini_research_model"):
        new = getattr(body, field)
        if new is not None:
            setattr(s, field, new.strip() or None)
    store.put_settings(ws, s)
    return _view(ws)


@router.get("/gemini-models", response_model=list[str])
async def gemini_models(ws: str = Depends(workspace)) -> list[str]:
    key = gemini_key(store.get_settings(ws))
    if not key:
        raise HTTPException(400, "Add a Gemini API key first.")
    try:
        return await asyncio.to_thread(lambda: Gemini(key).list_models())
    except Exception as e:
        raise HTTPException(502, f"Gemini: {type(e).__name__}: {e}")
