"use client";
import { useRef, useState } from "react";
import { fileUrl, robotsApi, useArtifact, useJob, type AsBuilt, type PhotoTag, type Robot, type Shotlist } from "@/lib/robots";
import { Log, stageStatus } from "./Onboarding";

const STAGES = [["2C", "Tag & dedupe photos"], ["2A", "As-built twin"], ["2B", "Missing-photo plan"]] as const;

export function RealSync({ robot, refresh, next }: { robot: Robot; refresh: () => void; next: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [drag, setDrag] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [flash, setFlash] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const { job, events, running } = useJob(robot.id, robot.last_jobs?.sync, () => refresh());
  const v = [job?.status, robot.counts?.photos];
  const { data: tags } = useArtifact<{ photos: PhotoTag[] }>(robot.id, "image_tags", v);
  const { data: asBuilt } = useArtifact<AsBuilt>(robot.id, "as_built", v);
  const { data: shots } = useArtifact<Shotlist>(robot.id, "shotlist", v);
  const st = stageStatus(events);
  const ready = robot.status === "ready";

  async function upload(files: File[]) {
    const imgs = files.filter((f) => /\.(jpe?g|png|webp)$/i.test(f.name));
    if (!imgs.length) return;
    setErr(null);
    if (robot.phase !== "real") { setFlash(true); setTimeout(() => setFlash(false), 1500); }
    setUploading(true);
    try { await robotsApi.uploadPhotos(robot.id, imgs); refresh(); }
    catch (e) { setErr((e as Error).message); }
    finally { setUploading(false); }
  }

  // photos: saved tags, overlaid with live events for ones still being processed
  const live = new Map(events.filter((e) => e.type === "photo").map((e) => [e.file as string, e]));
  const photos: PhotoTag[] = [...(tags?.photos ?? [])];
  for (const [file, e] of live) if (!photos.some((p) => p.file === file)) photos.push({ file, parts: e.parts ?? [], observations: e.observations ?? [], duplicate_of: e.duplicate_of });
  const added = asBuilt ? [...asBuilt.wires.map((w) => ({ kind: "wire", name: w.name, detail: `${w.from} → ${w.to}`, status: w.status })),
    ...asBuilt.components.map((c) => ({ kind: "component", name: c.name, detail: c.attached_to, status: c.in_stock_cad ? "in CAD" : "not in CAD" }))]
    : events.filter((e) => e.type === "added").map((e) => ({ kind: e.kind, name: e.name, detail: e.detail, status: e.status ?? "" }));
  const shotList = shots?.batches ?? [];

  return (
    <>
      {flash && <div className="reality-fx"><span>Bringing in reality…</span></div>}
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>Real-Sync</h1><div className="muted small">Real photos reshape the twin: tagged parts, traced wiring, add-ons, and what still needs photographing.</div></div>
        <div className="row">
          <input ref={input} type="file" multiple accept="image/jpeg,image/png,image/webp" hidden onChange={(e) => { upload(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          {robot.phase !== "real"
            ? <button className="red-pill" disabled={!ready || uploading || running} onClick={() => input.current?.click()}>Take the red pill · Real-Sync</button>
            : <button className="ghost" disabled={uploading || running} onClick={() => input.current?.click()}>+ Add photos</button>}
          {robot.phase === "real" && <button onClick={next}>Next: Failure Map →</button>}
        </div>
      </div>
      {robot.phase !== "real"
        ? <div className="banner sim">🔷 <span><b>Still in simulation.</b> Take the red pill to bring in reality — real photos of your robot.</span></div>
        : <div className="banner real">🔴 <span><b>Reality.</b> {photos.length} real photos are shaping the model — wiring, add-ons and wear the CAD never knew about.</span></div>}
      {!ready && <p className="err">Finish onboarding first.</p>}
      {err && <p className="err">{err}</p>}
      {job?.status === "error" && <p className="err">Real-Sync failed: {job.error}</p>}

      <div className={`upload${drag ? " drag" : ""}`} style={{ marginBottom: 12 }}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload(Array.from(e.dataTransfer.files)); }}
        onClick={() => ready && !running && input.current?.click()}>
        {uploading ? <><span className="spin" />Uploading…</> : running ? <><span className="spin" />Agents are working on your photos…</> : "Drop robot photos here (JPG / PNG / WebP) — or click"}
      </div>

      {(running || events.length > 0) && (
        <div className="pipe" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
          {STAGES.map(([k, label]) => (
            <div key={k} className={`pipe-card ${st[k]?.status ?? ""}`}>
              <b>{st[k]?.status === "done" ? "✓" : st[k]?.status === "running" ? <span className="spin" /> : "○"} {label}</b>
              <span className="muted">{st[k]?.label || (st[k]?.status === "done" ? "done" : st[k] ? "working…" : "waiting")}</span>
            </div>
          ))}
        </div>
      )}

      <div className="panel">
        <h2>Photo library ({photos.length})</h2>
        {photos.length ? (
          <div className="thumbs">
            {photos.map((p) => (
              <div key={p.file} className={`thumb pop${p.duplicate_of ? " dup" : ""}`} title={(p.observations || []).join("\n")}>
                <img src={fileUrl(robot.id, `photos/${p.file}`)} alt={p.file} loading="lazy" />
                <div className="cap">
                  {p.duplicate_of ? <span className="muted">duplicate</span> : p.parts.length || live.has(p.file) || tags ? (
                    <div className="tagline">{p.parts.slice(0, 6).map((id) => <span key={id}>{id}</span>)}{!p.parts.length && <i className="muted">no parts</i>}</div>
                  ) : <span><span className="spin" />tagging…</span>}
                </div>
              </div>
            ))}
          </div>
        ) : <div className="empty"><b>No photos yet</b>Walk around the robot and take 10–40 photos from different sides, including close-ups of joints, cables and boards.</div>}
      </div>

      <div className="grid2">
        <div className="panel">
          <h2>Added from photos ({added.length})</h2>
          <div className="list">
            {added.map((a, i) => (
              <div key={i} className="card pop row" style={{ animationDelay: `${i * 40}ms` }}>
                <span className="badge" style={{ background: a.kind === "wire" ? "#f0883e" : "#a855f7" }}>{a.kind}</span>
                <span style={{ flex: 1 }}><b>{a.name}</b> <span className="muted small">{a.detail}</span></span>
                <span className="muted small">{a.status}</span>
              </div>
            ))}
            {!added.length && <div className="muted small">Cables, boards, clamps and other real-world add-ons traced from the photos appear here.</div>}
          </div>
          {asBuilt?.notes?.length ? <><h3 style={{ marginTop: 12 }}>As-built notes</h3>
            {asBuilt.notes.slice(0, 12).map((n, i) => <div key={i} className="small" style={{ margin: "3px 0" }}><span className="badge b-mode">{n.category}</span> {n.text}</div>)}</> : null}
        </div>
        <div className="panel">
          <h2>Missing photos ({shotList.reduce((n, b) => n + b.shots.length, 0)})</h2>
          {shotList.map((b) => (
            <div key={b.id} style={{ marginBottom: 10 }}>
              <h3>Batch {b.id}: {b.title} <span className="muted">{b.pose}</span></h3>
              {b.shots.map((s) => (
                <div key={s.id} className="card pop" style={{ marginBottom: 6 }}>
                  <span className="k">{s.id}</span> <b>{s.title}</b>
                  <div className="small">{s.why}</div>
                  {s.tips && <div className="muted small">Tip: {s.tips}</div>}
                  {s.closes_modes.length > 0 && <div className="small" style={{ marginTop: 3 }}>Settles {s.closes_modes.map((m) => <code key={m} style={{ marginRight: 4 }}>{m}</code>)}</div>}
                </div>
              ))}
            </div>
          ))}
          {!shotList.length && <div className="muted small">After syncing, Morpheus lists only the extra angles that would settle open questions.</div>}
        </div>
      </div>

      {events.length > 0 && <><h3>Agent log</h3><Log events={events} height={220} /></>}
    </>
  );
}
