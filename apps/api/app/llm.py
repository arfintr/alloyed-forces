"""Gemini client used by every agent stage.

Keys are per workspace (entered on the Settings page, stored in the local DB, never
returned unmasked). GEMINI_API_KEY from the environment is only used when
ALLOW_SHARED_GEMINI_KEY=true, so a deployed instance never spends the host's key by default.

Every call names its `task` (e.g. "stage2c_tag_photo"). Tests swap the client for a fake
that answers by task, so the whole pipeline runs offline.
"""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models import WorkspaceSettings

DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
DEFAULT_RESEARCH_MODEL = os.getenv("GEMINI_RESEARCH_MODEL", DEFAULT_MODEL)

IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}


class LLMNotConfigured(RuntimeError):
    pass


class LLMError(RuntimeError):
    pass


@dataclass
class Part:
    """A non-text input: an image or a PDF."""
    data: bytes
    mime: str

    @classmethod
    def from_path(cls, path: Path) -> "Part":
        ext = path.suffix.lower()
        mime = IMAGE_MIME.get(ext) or ("application/pdf" if ext == ".pdf" else "application/octet-stream")
        return cls(path.read_bytes(), mime)


@dataclass
class LLMResult:
    data: Any
    sources: list[dict] = field(default_factory=list)   # [{title, url}] from search grounding


def gemini_key(settings: WorkspaceSettings) -> str | None:
    if settings.gemini_api_key:
        return settings.gemini_api_key
    if os.getenv("ALLOW_SHARED_GEMINI_KEY", "").lower() in ("1", "true", "yes"):
        return os.getenv("GEMINI_API_KEY") or None
    return None


def extract_json(text: str) -> Any:
    text = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1).strip()
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        raise LLMError(f"model returned no JSON: {text[:300]}")
    text = text[min(starts):]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # tolerate trailing prose after the JSON value
        dec = json.JSONDecoder()
        obj, _ = dec.raw_decode(text)
        return obj


class Gemini:
    def __init__(self, api_key: str, model: str | None = None, research_model: str | None = None) -> None:
        from google import genai  # imported lazily so tests don't need network
        self._genai = genai
        self.client = genai.Client(api_key=api_key)
        self.model = model or DEFAULT_MODEL
        self.research_model = research_model or DEFAULT_RESEARCH_MODEL

    def json(self, task: str, prompt: str, *, parts: list[Part] | None = None, system: str | None = None,
             search: bool = False, retries: int = 2) -> LLMResult:
        from google.genai import types

        contents: list[Any] = [prompt]
        for p in parts or []:
            contents.append(types.Part.from_bytes(data=p.data, mime_type=p.mime))
        cfg: dict[str, Any] = {"temperature": 0.2}
        if system:
            cfg["system_instruction"] = system
        if search:
            # Search grounding can't be combined with JSON mode, so ask for JSON in the prompt and parse it.
            cfg["tools"] = [types.Tool(google_search=types.GoogleSearch())]
            contents[0] = prompt + "\n\nUse Google Search. Respond with ONLY one JSON value, no prose."
        else:
            cfg["response_mime_type"] = "application/json"
        model = self.research_model if search else self.model

        last: Exception | None = None
        for attempt in range(retries + 1):
            try:
                resp = self.client.models.generate_content(model=model, contents=contents,
                                                           config=types.GenerateContentConfig(**cfg))
                data = extract_json(resp.text or "")
                return LLMResult(data=data, sources=_grounding_sources(resp))
            except Exception as e:  # transient API errors and malformed JSON both retry
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise LLMError(f"{task}: {type(last).__name__}: {last}")

    def list_models(self) -> list[str]:
        names = []
        for m in self.client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if "generateContent" in actions and "gemini" in (m.name or ""):
                names.append(m.name.removeprefix("models/"))
        return sorted(set(names))


def _grounding_sources(resp: Any) -> list[dict]:
    out, seen = [], set()
    for cand in getattr(resp, "candidates", None) or []:
        gm = getattr(cand, "grounding_metadata", None)
        for ch in (getattr(gm, "grounding_chunks", None) or []):
            web = getattr(ch, "web", None)
            if web and web.uri and web.uri not in seen:
                seen.add(web.uri)
                out.append({"title": web.title or web.domain or web.uri, "url": web.uri})
    return out


# Factory, swapped out in tests.
def make_llm(settings: WorkspaceSettings) -> Any:
    key = gemini_key(settings)
    if not key:
        raise LLMNotConfigured("Add a Gemini API key in Settings first.")
    return Gemini(key, settings.gemini_model, settings.gemini_research_model)
