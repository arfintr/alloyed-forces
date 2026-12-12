"use client";
import { useMemo, useState } from "react";
import { SEV_COLOR, fileUrl, robotsApi, statusLabel, useArtifact, useJob, type Manifest, type PhotoAnnotations, type Report, type Robot } from "@/lib/robots";
import { Log, stageStatus } from "./Onboarding";
import { UrdfTwin, linksFor } from "./FailureMap";

const STAGES = [["4A", "Inspect each photo"], ["4B", "Validate & rank"], ["4C", "Ground evidence"], ["5", "Forecast"]] as const;

export function Diagnose({ robot, refresh, next }: { robot: Robot; refresh: () => void; next: () => void }) {
  const [prompt, setPrompt] = useState("full inspection for all failure modes");
  const [err, setErr] = useState<string | null>(null);
  const [filter, setFilter] = useState<"active" | "all">("active");
  const [sel, setSel] = useState<string | null>(null);
  const [photoIdx, setPhotoIdx] = useState(0);
  const { job, events, running } = useJob(robot.id, robot.last_jobs?.diagnose, () => refresh());
  const v = [job?.status];
  const { data: report } = useArtifact<Report>(robot.id, "inspection_report", v);
  const { data: ann } = useArtifact<PhotoAnnotations>(robot.id, "photo_annotations", v);
  const { data: manifest } = useArtifact<Manifest>(robot.id, "manifest");
  const st = stageStatus(events);
  const canRun = robot.phase === "real" && !running;

  const list = useMemo(() => (report?.validated_failure_modes ?? []).filter((m) => filter === "all" || m.status === "confirmed" || m.status === "suspected"), [report, filter]);
  const current = list.find((m) => `${m.priority_rank}` === sel) ?? list[0];
  const photos = useMemo(() => {
    if (!current) return [];
    const entry = ann?.entries.find((e) => e.priority_rank === current.priority_rank);
    const out = (entry?.annotated_photos ?? []).map((a) => ({ src: fileUrl(robot.id, a.annotated_path), caption: a.caption, callouts: a.callouts, photo: a.photo }));
    for (const p of current.evidence_photos) if (!out.some((o) => o.photo === p)) out.push({ src: fileUrl(robot.id, `photos/${p}`), caption: "", callouts: [], photo: p });
    return out;
  }, [current, ann, robot.id]);
  const shown = photos[Math.min(photoIdx, photos.length - 1)];
  const assessments = events.filter((e) => e.type === "assessment");

  async function run() {
    setErr(null);
    try { await robotsApi.diagnose(robot.id, prompt); refresh(); } catch (e) { setErr((e as Error).message); }
  }

  return (
    <>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>Diagnose</h1><div className="muted small">Parallel vision agents inspect every photo against the failure tree, a validator cross-checks and ranks, then evidence is boxed on the photos.</div></div>
        {report && <button onClick={next}>Next: Forecast →</button>}
      </div>
      <div className="panel row">
        <input type="text" value={prompt} onChange={(e) => setPrompt(e.target.value)} style={{ flex: 1 }} placeholder="What should the inspection focus on?" />
        <button disabled={!canRun} onClick={run}>{running ? <><span className="spin" />Diagnosing…</> : report ? "Re-run diagnosis" : "Run diagnosis"}</button>
      </div>
      {robot.phase !== "real" && <p className="err">Sync real photos first (Real-Sync).</p>}
      {err && <p className="err">{err}</p>}
      {job?.status === "error" && <p className="err">Diagnosis failed: {job.error}</p>}

      {(running || (events.length > 0 && !report)) && (
        <>
          <div className="pipe" style={{ gridTemplateColumns: "repeat(4, 1fr)" }}>
            {STAGES.map(([k, label]) => (
              <div key={k} className={`pipe-card ${st[k]?.status ?? ""}`}>
                <b>{st[k]?.status === "done" ? "✓" : st[k]?.status === "running" ? <span className="spin" /> : "○"} {label}</b>
                <span className="muted">{st[k]?.label || (st[k]?.status === "done" ? "done" : st[k] ? "working…" : "waiting")}</span>
              </div>
            ))}
          </div>
          <div className="viewer">
            <Log events={events} height={360} />
            <div className="thumbs">
              {assessments.map((a) => (
                <div key={a.i} className="thumb pop" style={{ outline: a.flagged ? "2px solid #ef4444" : "none" }}>
                  <img src={fileUrl(robot.id, `photos/${a.image}`)} alt={a.image} />
                  <div className="cap">{a.flagged ? <b style={{ color: "#fca5a5" }}>⚠ {a.modes.join(", ")}</b> : <span style={{ color: "#6ee7b7" }}>✓ nothing flagged</span>}</div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      {report && (
        <>
          <div className="panel">
            <div className="row between"><h2 style={{ margin: 0 }}>Summary</h2><span className="muted small">{report.counts.images_assessed} photos · {new Date(report.generated_at).toLocaleString()}</span></div>
            <p className="small" style={{ marginBottom: 6 }}>{report.executive_summary}</p>
            <div className="row small">
              <span className="badge b-confirmed">{report.counts.confirmed} confirmed</span><span className="badge b-suspected">{report.counts.suspected} suspected</span>
              <span className="badge b-inconclusive">{report.counts.inconclusive} inconclusive</span><span className="badge b-not_detected">{report.counts.not_detected} cleared</span>
            </div>
          </div>
          <div className="diag">
            <div>
              {robot.urdf && current && <div style={{ marginBottom: 12 }}><UrdfTwin robotId={robot.id} urdfPath={robot.urdf}
                highlight={linksFor(manifest, [current.part_id])} color={SEV_COLOR[current.severity]} height={300} /></div>}
              {current && (
                <div className="panel annot">
                  <div className="row"><span className="badge b-mode">{current.failure_mode_id}</span><span className={`badge b-${current.status}`}>{statusLabel(current.status)}</span>
                    <span className={`badge sev-${current.severity}`}>{current.severity}</span><b>{current.failure_mode_title}</b></div>
                  <p className="small">{current.summary}</p>
                  <div className="small" style={{ color: "#fde68a" }}>⏱ {current.time_to_failure_estimate}{current.ttf_rationale ? ` — ${current.ttf_rationale}` : ""}</div>
                  <div className="small" style={{ color: "#93c5fd", marginTop: 4 }}>→ {current.recommended_action}</div>
                  {shown ? <div style={{ marginTop: 10 }}>
                    <img src={shown.src} alt={shown.photo} />
                    {shown.caption && <p className="small">{shown.caption}</p>}
                    {shown.callouts.map((c, i) => <div key={i} className="callout" style={{ ["--c" as string]: SEV_COLOR[c.color_role] ?? "#60a5fa" }}><b>{i + 1}. {c.label}</b> <span className="muted">{c.detail}</span></div>)}
                    {photos.length > 1 && <div className="row" style={{ marginTop: 6 }}>{photos.map((p, i) => <button key={p.src} className={`mini ${i === photoIdx ? "on" : "ghost"}`} onClick={() => setPhotoIdx(i)}>{i + 1}</button>)}</div>}
                  </div> : <p className="muted small">No photo evidence for this mode{current.status === "inconclusive" ? " — it needs a different check (see the action above)" : ""}.</p>}
                </div>
              )}
            </div>
            <div className="panel" style={{ margin: 0 }}>
              <div className="row" style={{ marginBottom: 8 }}>
                <button className={`mini ${filter === "active" ? "on" : "ghost"}`} onClick={() => setFilter("active")}>Active ({(report.counts.confirmed ?? 0) + (report.counts.suspected ?? 0)})</button>
                <button className={`mini ${filter === "all" ? "on" : "ghost"}`} onClick={() => setFilter("all")}>All {report.validated_failure_modes.length}</button>
              </div>
              <div className="list">
                {list.map((m, i) => (
                  <div key={m.priority_rank} className={`fcard pop${current?.priority_rank === m.priority_rank ? " sel" : ""}`} style={{ ["--c" as string]: SEV_COLOR[m.severity], animationDelay: `${Math.min(i, 15) * 50}ms` }}
                    onClick={() => { setSel(`${m.priority_rank}`); setPhotoIdx(0); }}>
                    <div className="row"><b style={{ color: "#93c5fd", fontSize: 11 }}>#{m.priority_rank}</b><span className="badge b-mode">{m.failure_mode_id}</span>
                      <span className={`badge b-${m.status}`}>{statusLabel(m.status)}</span><span className={`badge sev-${m.severity}`}>{m.severity}</span>
                      <span className="muted small" style={{ marginLeft: "auto" }}>risk {m.risk_score}</span></div>
                    <div className="t">{m.part_id ? `${m.part_id} · ` : ""}{m.failure_mode_title}</div>
                    <div className="ttf">⏱ {m.time_to_failure_estimate}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
          {report.recommended_next_captures.length > 0 && <div className="panel" style={{ marginTop: 14 }}><h2>To settle what&apos;s still uncertain</h2>
            <ul style={{ margin: 0 }}>{report.recommended_next_captures.map((c, i) => <li key={i} className="small">{c}</li>)}</ul></div>}
        </>
      )}
      {!report && !running && !events.length && robot.phase === "real" && <div className="empty"><b>Not diagnosed yet</b>Run a diagnosis to inspect the synced photos.</div>}
    </>
  );
}
