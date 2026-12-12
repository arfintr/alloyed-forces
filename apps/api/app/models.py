"""Core domain models. SOURCE OF TRUTH for the data contract.

The web app mirrors these in apps/web/lib/types.ts — if you change a model
here, update that file too (or wire up openapi-typescript, see TODO in docs).
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- Robot / components ----------

class ComponentKind(str, Enum):
    actuator = "actuator"
    motor = "motor"
    sensor = "sensor"
    camera = "camera"
    battery = "battery"
    compute = "compute"
    controller = "controller"
    joint = "joint"
    link = "link"
    end_effector = "end_effector"
    wheel = "wheel"
    cable = "cable"
    other = "other"


class Vec3(BaseModel):
    x: float = 0
    y: float = 0
    z: float = 0


class Component(BaseModel):
    id: str
    name: str
    kind: ComponentKind
    parent_id: str | None = None          # kinematic / assembly tree
    position: Vec3 = Field(default_factory=Vec3)   # placement in the 3D twin
    size: Vec3 = Field(default_factory=lambda: Vec3(x=0.1, y=0.1, z=0.1))
    part_number: str | None = None
    confidence: float = 1.0                # from vision mapping
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeviceStatus(str, Enum):
    processing = "processing"   # photos uploaded, mapping in progress
    ready = "ready"
    error = "error"


class Device(BaseModel):
    id: str
    name: str
    model_name: str
    photo_urls: list[str] = Field(default_factory=list)
    status: DeviceStatus = DeviceStatus.processing
    components: list[Component] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_now)


# ---------- Failure map ----------

class FailureNode(BaseModel):
    """Node in the failure-mode tree (FMEA-style).

    Root nodes are symptoms ("arm drifts left"); children are causes, down to
    leaf root-causes tied to a specific component.
    """
    id: str
    title: str
    description: str = ""
    component_id: str | None = None
    severity: int = Field(5, ge=1, le=10)
    occurrence: int = Field(5, ge=1, le=10)   # prior likelihood
    detection: int = Field(5, ge=1, le=10)
    signals: list[str] = Field(default_factory=list)  # telemetry keys that evidence this
    remediation: str = ""
    children: list[FailureNode] = Field(default_factory=list)


class FailureMap(BaseModel):
    device_id: str
    roots: list[FailureNode]
    generated_at: datetime = Field(default_factory=_now)
    version: int = 1


# ---------- Real-sync telemetry ----------

class SyncEvent(BaseModel):
    device_id: str
    timestamp: datetime = Field(default_factory=_now)
    source: str = "agent"               # agent | alloy | antioch | manual
    signals: dict[str, float | str | bool] = Field(default_factory=dict)
    logs: list[str] = Field(default_factory=list)


# ---------- Diagnosis ----------

class Suspect(BaseModel):
    failure_node_id: str
    title: str
    component_id: str | None = None
    probability: float = Field(ge=0, le=1)
    evidence: list[str] = Field(default_factory=list)
    remediation: str = ""


class Diagnosis(BaseModel):
    device_id: str
    suspects: list[Suspect]
    created_at: datetime = Field(default_factory=_now)
    trigger: str = "sync"               # sync | user_report


class ProblemReport(BaseModel):
    """'I have this problem' — user-described symptom."""
    description: str
    component_id: str | None = None
    observed_at: datetime | None = None


# ---------- Integration artifact ----------

class TwinArtifact(BaseModel):
    """The single artifact pushed to external platforms (Alloy, Antioch, ...).

    Self-contained: everything a downstream platform needs to understand the
    robot and its failure surface.
    """
    schema_version: str = "0.1.0"
    device: Device
    failure_map: FailureMap
    latest_diagnosis: Diagnosis | None = None


# ---------- Workspaces ----------

class WorkspaceSettings(BaseModel):
    """Per-workspace config. Stored server-side; keys are never returned unmasked."""
    alloy_api_key: str | None = None
    antioch_api_key: str | None = None
    gemini_api_key: str | None = None
    gemini_model: str | None = None          # vision / reasoning model, e.g. gemini-2.5-flash
    gemini_research_model: str | None = None # model used with Google Search grounding


def mask_key(key: str | None) -> str | None:
    if not key:
        return None
    return f"{key[:3]}…{key[-4:]}" if len(key) > 8 else "…"
