"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { RadialTree } from "@/components/robot/RadialTree";
import { fileUrl, robotsApi, useArtifact, useJob, type FailureTree, type JobEvent, type Manifest, type Mode, type Compound, type Part, type Robot, type Source } from "@/lib/robots";

const STAGES = [
  ["1A", "CAD, datasheets & docs"],
  ["research", "Research agent"],
  ["catalog", "Parts catalog"],
  ["parts", "Part research agents"],
  ["1B", "Failure tree"],
] as const;
type View = "files" | "sources" | "parts" | "tree";
const VIEW_FOR: Record<string, View> = { "1A": "files", research: "sources", catalog: "parts", parts: "parts", "1B": "tree" };

const STAGE_NAMES: Record<string, string> = {
  "1A": "CAD, datasheets & docs", research: "Research agent", catalog: "Parts catalog", parts: "Part research agents", "1B": "Failure tree",
  "2C": "Tag & dedupe photos", "2A": "As-built twin", "2B": "Missing-photo plan",
  "4A": "Inspect each photo", "4B": "Validate & rank", "4C": "Ground evidence", "5": "Forecast & design feedback",
};

export function logLine(e: JobEvent): { text: string; cls: string } | null {
  switch (e.type) {
    case "stage": return { text: `${e.status === "done" ? "✓" : "→"} ${STAGE_NAMES[e.stage] ?? e.stage}${e.label && e.status === "done" ? ` — ${e.label}` : ""}`, cls: e.status === "done" ? "ok" : "hl" };
    case "log": return { text: e.text, cls: e.level ?? "" };
    case "file": return { text: `${e.kind === "urdf" ? "★ URDF" : e.kind.toUpperCase()} ${e.name}${e.detail ? `  (${e.detail})` : ""}`, cls: e.kind === "urdf" ? "ok" : "" };
    case "source": return { text: `🔎 ${e.title} — ${e.url}`, cls: "" };
    case "part": return { text: `+ ${e.part.id} ${e.part.name}`, cls: "" };
    case "part_research": return { text: `🔬 ${e.id} ${e.name}: ${e.summary}`, cls: "" };
    case "mode": return { text: `◆ ${e.mode.id} ${e.mode.title}`, cls: "" };
    case "compound": return { text: `◆ ${e.compound.id} ${e.compound.title}`, cls: "" };
    case "photo": return { text: e.duplicate_of ? `⧉ ${e.file} duplicate of ${e.duplicate_of}` : `📷 ${e.file} → ${(e.parts || []).join(", ") || "no catalog parts"}`, cls: "" };
    case "added": return { text: `+ ${e.kind} ${e.name}${e.detail ? ` (${e.detail})` : ""}`, cls: "" };
    case "note": return { text: `· ${e.note.category}: ${e.note.text}`, cls: "" };
    case "shot": return { text: `◎ ${e.shot.id} ${e.shot.title}`, cls: "" };
    case "assessment": return { text: `🔍 ${e.image}: ${e.findings} findings, ${e.flagged} flagged ${e.modes?.length ? `(${e.modes.join(", ")})` : ""}`, cls: e.flagged ? "warn" : "" };
    case "ranked": return { text: `#${e.mode.priority_rank} ${e.mode.failure_mode_id} ${e.mode.status}`, cls: e.mode.status === "confirmed" ? "error" : e.mode.status === "suspected" ? "warn" : "" };
    case "annotated": return { text: `🖍 ${e.failure_mode_id} → ${e.path}`, cls: "" };
    case "design": return { text: `📐 ${e.item.fix}`, cls: "" };
    case "done": return { text: `✓ ${e.summary || "done"}`, cls: "ok" };
    default: return null;
  }
}

export function Log({ events, height = 420 }: { events: JobEvent[]; height?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { ref.current?.scrollTo({ top: ref.current.scrollHeight }); }, [events.length]);
  return (
    <div className="log" ref={ref} style={{ height }}>
      {events.map((e) => { const l = logLine(e); return l ? <div key={e.i} className={`pop ${l.cls}`}>{l.text}</div> : null; })}
      {!events.length && <div className="muted">Waiting for the agents…</div>}
    </div>
  );
}

export function stageStatus(events: JobEvent[]) {
  const st: Record<string, { status: string; label: string }> = {};
  for (const e of events) if (e.type === "stage") st[e.stage] = { status: e.status, label: e.label };
  return st;
}

export function Onboarding({ robot, refresh, next }: { robot: Robot; refresh: () => void; next: () => void }) {
  const jobId = robot.last_jobs?.onboard;
  const { job, events, running } = useJob(robot.id, jobId, () => refresh());
  const done = robot.status === "ready";
  const { data: manifest } = useArtifact<Manifest>(robot.id, "manifest", [done, job?.status]);
  const { data: tree } = useArtifact<FailureTree>(robot.id, "failure_tree", [done, job?.status]);
  const [view, setView] = useState<View | null>(null);
  const [rerunErr, setRerunErr] = useState<string | null>(null);

  const st = stageStatus(events);
  const current = [...STAGES].reverse().find(([k]) => st[k]?.status === "running")?.[0];
  const autoView: View = current ? VIEW_FOR[current] : done ? "tree" : "files";
  const shown = view ?? autoView;

  // live collections from events, falling back to saved artifacts when the job log isn't available
  const files = events.filter((e) => e.type === "file");
  const sources: Source[] = events.some((e) => e.type === "source") ? events.filter((e) => e.type === "source") as unknown as Source[] : manifest?.sources ?? [];
  const parts: Part[] = useMemo(() => {
    const evParts = events.filter((e) => e.type === "part").map((e) => e.part as Part);
    const base = (manifest?.parts_catalog?.length ? manifest.parts_catalog : evParts);
    const research = new Map(events.filter((e) => e.type === "part_research").map((e) => [e.id, e]));
    return base.map((p) => (p.research || !research.has(p.id) ? p : { ...p, research: { summary: research.get(p.id)!.summary, specs: {}, limits: [], known_issues: research.get(p.id)!.known_issues ?? [], sources: research.get(p.id)!.sources ?? [] } }));
  }, [events, manifest]);
  const modes: Mode[] = tree?.modes ?? events.filter((e) => e.type === "mode").map((e) => e.mode as Mode);
  const compounds: Compound[] = tree?.compounds ?? events.filter((e) => e.type === "compound").map((e) => e.compound as Compound);
  const visible = tree ? undefined : new Set([...modes.map((m) => m.id), ...compounds.map((c) => c.id)]);

  return (
    <>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>Onboarding</h1><div className="muted small">{robot.docs_folder ? `Docs folder: ${robot.docs_folder}` : "No local folder"} · research {robot.research ? "on" : "off"}</div></div>
        <div className="row">
          {!running && <button className="ghost mini" onClick={async () => {
            setRerunErr(null);
            try { await robotsApi.reonboard(robot.id); refresh(); } catch (e) { setRerunErr((e as Error).message); }
          }}>Re-run</button>}
          {done && <button onClick={next}>Next: Real-Sync →</button>}
        </div>
      </div>
      <div className="banner sim">🔷 <span><b>Simulation.</b> The robot as designed — from CAD, datasheets, docs and web research.</span></div>
      {rerunErr && <p className="err">{rerunErr}</p>}
      {job?.status === "error" && <p className="err">Onboarding failed: {job.error}</p>}

      <div className="pipe">
        {STAGES.map(([k, label]) => {
          const s = st[k];
          const skipped = !s && done;
          return (
            <div key={k} className={`pipe-card ${s?.status ?? ""}`}>
              <b>{s?.status === "done" ? "✓" : s?.status === "running" ? <span className="spin" /> : "○"} {label}</b>
              <span className="muted">{s?.status === "done" ? s.label || "done" : s?.status === "running" ? "working…" : skipped ? "skipped" : "waiting"}</span>
            </div>
          );
        })}
      </div>

      <div className="viewer">
        <Log events={events} />
        <div className="panel" style={{ margin: 0, minHeight: 420 }}>
          <div className="row" style={{ marginBottom: 10 }}>
            {(["files", "sources", "parts", "tree"] as View[]).map((v) => (
              <button key={v} className={`mini ${shown === v ? "on" : "ghost"}`} onClick={() => setView(v)}>
                {v === "files" ? `Docs & CAD (${files.length})` : v === "sources" ? `Sources (${sources.length})` : v === "parts" ? `Parts (${parts.length})` : `Failure map (${modes.length})`}
              </button>
            ))}
            {view && <button className="mini ghost" onClick={() => setView(null)}>follow live</button>}
          </div>

          {shown === "files" && (files.length ? (
            <>
              <div className="thumbs" style={{ marginBottom: 10 }}>
                {files.filter((f) => f.kind === "render").map((f) => (
                  <div key={f.i} className="thumb pop" style={{ aspectRatio: "4/3", background: "#e5e7eb" }}>
                    <img src={fileUrl(robot.id, `folder/${f.path}`)} alt={f.name} />
                    <div className="cap">{f.name.split("/").pop()}</div>
                  </div>
                ))}
              </div>
              <div className="cards">
                {files.filter((f) => f.kind !== "render").map((f) => (
                  <div key={f.i} className="card pop"><span className="k">{f.kind === "urdf" ? "★ URDF" : f.kind.toUpperCase()}</span><div style={{ wordBreak: "break-all" }}>{f.name}</div>{f.detail && <div className="muted small">{f.detail}</div>}</div>
                ))}
              </div>
            </>
          ) : <div className="empty"><b>No local docs or CAD</b>Add a folder or upload documents when onboarding to include them.</div>)}

          {shown === "sources" && (sources.length ? (
            <div className="cards">
              {sources.map((s, i) => (
                <div key={s.url + i} className="card src pop"><span className="k">{(s.kind || "web").toUpperCase()}</span><div><b>{s.title}</b></div>
                  <a href={s.url} target="_blank" rel="noreferrer">{s.url}</a>{s.why && <div className="muted small">{s.why}</div>}</div>
              ))}
            </div>
          ) : <div className="empty"><b>{robot.research ? "Searching…" : "Web research off"}</b>Sources the research agent finds appear here.</div>)}

          {shown === "parts" && (parts.length ? (
            <div className="cards">
              {parts.map((p) => (
                <div key={p.id} className="card pop">
                  <div className="row between"><span className="k">{p.id}</span><span className="muted small">{p.category}</span></div>
                  <b>{p.name}</b>{p.part_number && <div className="muted small">{p.part_number}</div>}
                  {p.research ? <div className="small" style={{ marginTop: 4, color: "#a7f3d0" }}>🔬 {p.research.summary}
                    {p.research.known_issues?.length > 0 && <div style={{ color: "#fde68a" }}>⚠ {p.research.known_issues[0]}</div>}</div>
                    : st.parts?.status === "running" && <div className="muted small"><span className="spin" />researching…</div>}
                </div>
              ))}
            </div>
          ) : <div className="empty"><b>Catalog not built yet</b>Parts appear as the agent catalogs them.</div>)}

          {shown === "tree" && (modes.length ? (
            <RadialTree modes={modes} compounds={compounds} visible={visible} center={robot.model} size={560} />
          ) : <div className="empty"><b>No failure tree yet</b>Failure modes appear here as they&apos;re identified.</div>)}
        </div>
      </div>
      {manifest?.summary && <div className="panel" style={{ marginTop: 14 }}><h2>Robot summary</h2><p style={{ margin: 0 }}>{manifest.summary}</p>
        {manifest.known_issues?.length > 0 && <><h3 style={{ marginTop: 10 }}>Known issues from research</h3><ul style={{ margin: 0 }}>{manifest.known_issues.slice(0, 8).map((k, i) => <li key={i} className="small">{k}</li>)}</ul></>}</div>}
    </>
  );
}
