import { getWorkspaceId } from "./workspace";
import type {
  DashboardItem, Device, Diagnosis, FailureMap, FleetReport, IntegrationStatus, PushReceipt, SyncEvent, WorkspaceSettingsView,
} from "./types";

// Same-origin proxy (app/api/[...path]/route.ts) forwards to the FastAPI service.
export const API_URL = "/api";

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Workspace-Id", getWorkspaceId());
  const res = await fetch(`${API_URL}${path}`, { ...init, headers });
  if (!res.ok) {
    const text = await res.text();
    let msg = text;
    try { msg = JSON.parse(text).detail ?? text; } catch {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json() as Promise<T>;
}
const json = (body: unknown, method = "POST"): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
});

export const api = {
  onboard: (form: FormData) => req<Device>("/onboarding", { method: "POST", body: form }),
  devices: () => req<Device[]>("/devices"),
  device: (id: string) => req<Device>(`/devices/${id}`),
  failureMap: (id: string) => req<FailureMap>(`/devices/${id}/failure-map`),
  syncs: (id: string) => req<SyncEvent[]>(`/devices/${id}/syncs`),
  diagnose: (id: string) => req<Diagnosis>(`/devices/${id}/diagnose`, { method: "POST" }),
  reportProblem: (id: string, description: string, component_id?: string) =>
    req<Diagnosis>(`/devices/${id}/problems`, json({ description, component_id })),
  topProblems: (limit = 10) => req<DashboardItem[]>(`/dashboard/top-problems?limit=${limit}`),
  fleetReport: () => req<FleetReport>("/reports/fleet"),
  integrations: () => req<IntegrationStatus[]>("/integrations"),
  artifactUrl: (id: string) => `${API_URL}/devices/${id}/artifact?ws=${getWorkspaceId()}`,
  settings: () => req<WorkspaceSettingsView>("/settings"),
  updateSettings: (body: { alloy_api_key?: string; antioch_api_key?: string; gemini_api_key?: string; gemini_model?: string; gemini_research_model?: string }) =>
    req<WorkspaceSettingsView>("/settings", json(body, "PUT")),
  pushArtifact: (id: string, name: string) =>
    req<PushReceipt>(`/devices/${id}/integrations/${name}/push`, { method: "POST" }),
  pushes: (id: string) => req<PushReceipt[]>(`/devices/${id}/integrations/pushes`),
};
