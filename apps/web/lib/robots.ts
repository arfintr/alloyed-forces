"use client";
/**
 * Robots API (the working Morpheus flow) + job streaming hook.
 * Shapes mirror apps/api/app/robots/pipeline.py normalizers.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { API_URL } from "./api";
import { getWorkspaceId } from "./workspace";

// ------------------------------------------------------------------ types
export interface Robot {
  id: string; name: string; model: string; status: "onboarding" | "ready" | "error"; phase: "sim" | "real";
  docs_folder: string | null; urdf: string | null; created_at: string; summary?: string; robot_type?: string; research?: boolean;
  counts: Partial<Record<"parts" | "modes" | "compounds" | "photos" | "confirmed" | "suspected" | "inconclusive" | "cleared", number>>;
  top_priority?: string | null; last_jobs?: Partial<Record<"onboard" | "sync" | "diagnose", string>>;
  artifacts: Record<string, boolean>; running: JobView[];
}

export interface Part {
  id: string; name: string; category: string; description: string; material: string; part_number: string;
  urdf_link: string; specs: Record<string, string>;
  research?: { summary: string; specs: Record<string, string>; limits: string[]; known_issues: string[]; sources: Source[] };
}
export interface Source { title: string; url: string; kind?: string; why?: string }
export interface Manifest {
  robot_id: string; robot_model: string; summary: string; robot_type: string; materials: string;
  subsystems: { id: string; name: string; parts: string[] }[]; parts_catalog: Part[];
  key_facts: string[]; known_issues: string[]; sources: Source[];
  cad: { urdf: { path: string; links: string[]; joints: { name: string; type: string; lower: number | null; upper: number | null }[] } | null; docs_folder: string | null };
}
export interface Mode {
  id: string; title: string; family: string; mechanism: string; applicable_parts: string[]; detections: string[];
  visual_sufficiency: "confirm" | "suspect" | "none"; visual_cues: string; false_positive_warnings: string; severity_hint: number;
}
export interface Compound { id: string; title: string; referenced_modes: string[]; why: string }
export interface FailureTree { modes: Mode[]; compounds: Compound[]; detection_modalities: Record<string, string> }
export interface PhotoTag {
  file: string; duplicate_of?: string | null; view?: string; parts: string[]; observations: string[];
  wiring?: string[]; fasteners?: string[]; quality?: string; error?: string;
}
export interface AsBuilt {
  wires: { name: string; from: string; to: string; route: string; status: string }[];
  components: { name: string; kind: string; attached_to: string; in_stock_cad: boolean }[];
  notes: { category: string; text: string; parts: string[] }[];
}
export interface Shot { id: string; title: string; why: string; highlight: string[]; closes_modes: string[]; tips: string }
export interface Shotlist { batches: { id: string; title: string; pose: string; shots: Shot[] }[] }
export type Status = "confirmed" | "suspected" | "inconclusive" | "not_detected";
export interface Finding {
  priority_rank: number; failure_mode_id: string; failure_mode_title: string; part_id: string; part_name: string;
  status: Status; confidence: string; severity: "critical" | "high" | "medium" | "low"; severity_score: number;
  likelihood_score: number; risk_score: number; ttf_bucket: string; ttf_hours_min: number; time_to_failure_estimate: string;
  ttf_rationale: string; evidence_photos: string[]; summary: string; recommended_action: string;
}
export interface Report {
  run_id: string; generated_at: string; prompt: string; executive_summary: string;
  counts: Record<string, number>; validated_failure_modes: Finding[];
  compound_rollups: { compound_id: string; title: string; risk_level: string; why: string }[];
  coverage_gaps: string[]; recommended_next_captures: string[];
}
export interface Callout { bbox: number[]; label: string; detail: string; color_role: string }
export interface AnnotatedPhoto { photo: string; annotated_path: string; caption: string; callouts: Callout[] }
export interface PhotoAnnotations { entries: { priority_rank: number; failure_mode_id: string; annotated_photos: AnnotatedPhoto[] }[] }
export interface Forecast {
  maintenance: { when: string; action: string; modes: string[] }[];
  design_feedback: { fix: string; why: string; modes: string[] }[];
  consequences: Record<string, string>;
}
export interface DebugResult {
  stage: string; observations: string[]; verdict: string; recommended_fix: string; safety: string;
  ranked_hypotheses: { failure_mode_id: string; title: string; confidence: string; why: string }[];
  evidence_requests: { kind: string; ask: string; separates?: string[] }[];
}
export interface DebugSession { id: string; created_at: string; report: string; turns: { at: string; user: string; photo: string | null; result: DebugResult }[] }
export interface Incident {
  file: string; bytes: number; topics: Record<string, number>; messages: number; download: string;
  alloy?: { path: string; files: string[]; bytes: number; app_url?: string }; alloy_error?: string;
}
export interface JobEvent { i: number; t: string; type: string; [k: string]: any }   // eslint-disable-line @typescript-eslint/no-explicit-any
export interface JobView {
  id: string; robot_id: string; kind: string; status: "running" | "done" | "error"; error: string | null;
  events: JobEvent[]; next: number;
}

// ------------------------------------------------------------------ fetch
async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Workspace-Id", getWorkspaceId());
  const res = await fetch(`${API_URL}${path}`, { ...init, headers, cache: "no-store" });
  if (!res.ok) {
    const text = await res.text();
    let msg: unknown = text;
    try { msg = JSON.parse(text).detail ?? text; } catch {}
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return res.json() as Promise<T>;
}
const post = (body: unknown): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const robotsApi = {
  list: () => req<Robot[]>("/robots"),
  get: (id: string) => req<Robot>(`/robots/${id}`),
  create: (form: FormData) => req<{ robot: Robot; job_id: string }>("/robots", { method: "POST", body: form }),
  remove: (id: string) => req(`/robots/${id}`, { method: "DELETE" }),
  artifact: <T,>(id: string, key: string) => req<T>(`/robots/${id}/artifacts/${key}`),
  job: (id: string, job: string, since = 0) => req<JobView>(`/robots/${id}/jobs/${job}?since=${since}`),
  reonboard: (id: string) => req<{ job_id: string }>(`/robots/${id}/onboard`, { method: "POST" }),
  uploadPhotos: (id: string, files: File[]) => {
    const f = new FormData();
    files.forEach((x) => f.append("photos", x));
    return req<{ job_id: string; saved: string[] }>(`/robots/${id}/photos`, { method: "POST", body: f });
  },
  resync: (id: string) => req<{ job_id: string }>(`/robots/${id}/sync`, { method: "POST" }),
  diagnose: (id: string, prompt: string) => req<{ job_id: string }>(`/robots/${id}/diagnose`, post({ prompt })),
  debug: (id: string, form: FormData) => req<DebugSession>(`/robots/${id}/debug`, { method: "POST", body: form }),
  debugSessions: (id: string) => req<DebugSession[]>(`/robots/${id}/debug`),
  incident: (id: string, session_id: string | null, push: boolean) => req<Incident>(`/robots/${id}/incidents`, post({ session_id, push })),
  pushBundle: (id: string) => req<{ path: string; files: string[]; app_url?: string }>(`/robots/${id}/push/alloy`, { method: "POST" }),
  geminiModels: () => req<string[]>("/settings/gemini-models"),
};

/** URL for an image/file served by the API (adds the workspace so <img> works without headers). */
export function fileUrl(robotId: string, areaAndPath: string): string {
  const [area, ...rest] = areaAndPath.split("/");
  return `${API_URL}/robots/${robotId}/file/${area}/${rest.map(encodeURIComponent).join("/")}?ws=${getWorkspaceId()}`;
}

// ------------------------------------------------------------------ hooks
export function useArtifact<T>(robotId: string, key: string, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const load = useCallback(() => {
    robotsApi.artifact<T>(robotId, key).then(setData, () => setData(null));
  }, [robotId, key]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [load, ...deps]);
  return { data, reload: load };
}

/** Polls a job and accumulates its events. `onEvent` fires once per new event (for animations). */
export function useJob(robotId: string, jobId: string | null | undefined, onFinish?: (j: JobView) => void) {
  const [job, setJob] = useState<JobView | null>(null);
  const [events, setEvents] = useState<JobEvent[]>([]);
  const finishRef = useRef(onFinish);
  finishRef.current = onFinish;

  useEffect(() => {
    if (!jobId) { setJob(null); setEvents([]); return; }
    let since = 0, stop = false, timer: ReturnType<typeof setTimeout>;
    setEvents([]);
    const tick = async () => {
      try {
        const j = await robotsApi.job(robotId, jobId, since);
        if (stop) return;
        since = j.next;
        if (j.events.length) setEvents((prev) => [...prev, ...j.events]);
        setJob(j);
        if (j.status !== "running") { finishRef.current?.(j); return; }
      } catch { /* transient: keep polling */ }
      if (!stop) timer = setTimeout(tick, 700);
    };
    tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [robotId, jobId]);

  return { job, events, running: job?.status === "running" };
}

export const STATUS_COLOR: Record<string, string> = {
  confirmed: "#ef4444", suspected: "#f97316", inconclusive: "#64748b", not_detected: "#10b981",
};
export const SEV_COLOR: Record<string, string> = { critical: "#ef4444", high: "#f97316", medium: "#eab308", low: "#38bdf8" };
export const statusLabel = (s: string) => (s === "not_detected" ? "cleared" : s);
