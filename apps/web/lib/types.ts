// Mirrors apps/api/app/models.py (source of truth). Keep in sync.
export type ComponentKind =
  | "actuator" | "motor" | "sensor" | "camera" | "battery" | "compute" | "controller"
  | "joint" | "link" | "end_effector" | "wheel" | "cable" | "other";

export interface Vec3 { x: number; y: number; z: number }

export interface Component {
  id: string; name: string; kind: ComponentKind; parent_id: string | null;
  position: Vec3; size: Vec3; part_number: string | null; confidence: number;
  metadata: Record<string, unknown>;
}

export interface Device {
  id: string; name: string; model_name: string; photo_urls: string[];
  status: "processing" | "ready" | "error"; components: Component[]; created_at: string;
}

export interface FailureNode {
  id: string; title: string; description: string; component_id: string | null;
  severity: number; occurrence: number; detection: number; signals: string[];
  remediation: string; children: FailureNode[];
}

export interface FailureMap { device_id: string; roots: FailureNode[]; generated_at: string; version: number }

export interface SyncEvent {
  device_id: string; timestamp: string; source: string;
  signals: Record<string, number | string | boolean>; logs: string[];
}

export interface Suspect {
  failure_node_id: string; title: string; component_id: string | null;
  probability: number; evidence: string[]; remediation: string;
}

export interface Diagnosis { device_id: string; suspects: Suspect[]; created_at: string; trigger: "sync" | "user_report" }

export interface DashboardItem { device_id: string; device_name: string; suspect: Suspect }

export interface FleetReport { device_count: number; diagnosis_count: number; top_failure_modes: [string, number][] }

export interface IntegrationStatus { name: string; configured: boolean }

export interface PushReceipt {
  integration: string; path: string; prefix: string; files: string[];
  bytes: number; pushed_at: string; app_url?: string;
}

export interface WorkspaceSettingsView {
  workspace_id: string;
  alloy_api_key: string | null;    // masked, e.g. "ak_…903H"
  antioch_api_key: string | null;
  gemini_api_key: string | null;   // masked
  gemini_model: string;
  gemini_research_model: string;
}
