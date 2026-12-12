"use client";
import { useEffect, useState } from "react";
import { fileUrl, robotsApi, type DebugSession, type Incident, type Robot } from "@/lib/robots";

const CHIPS = ["Camera keeps disconnecting when the arm moves", "A joint went limp mid-task", "Gripper slips when picking objects",
  "Base rocks on fast reaches", "Arm sags after holding a pose"];

export function Debug({ robot }: { robot: Robot }) {
  const [sessions, setSessions] = useState<DebugSession[]>([]);
  const [sess, setSess] = useState<DebugSession | null>(null);
  const [text, setText] = useState("");
  const [photo, setPhoto] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [inc, setInc] = useState<Incident | null>(null);
  const [incBusy, setIncBusy] = useState(false);

  useEffect(() => { robotsApi.debugSessions(robot.id).then((s) => { setSessions(s); }, () => {}); }, [robot.id]);

  async function send() {
    if (!text.trim() && !photo) return;
    setBusy(true); setErr(null);
    const f = new FormData();
    if (sess) { f.append("session_id", sess.id); f.append("evidence", text.trim()); } else f.append("report", text.trim());
    if (photo) f.append("photo", photo);
    try {
      const s = await robotsApi.debug(robot.id, f);
      setSess(s); setText(""); setPhoto(null); setInc(null);
      setSessions((prev) => [...prev.filter((p) => p.id !== s.id), s]);
    } catch (e) { setErr((e as Error).message); }
    finally { setBusy(false); }
  }

  async function mcap() {
    setIncBusy(true); setErr(null);
    try { setInc(await robotsApi.incident(robot.id, sess?.id ?? null, true)); } catch (e) { setErr((e as Error).message); }
    finally { setIncBusy(false); }
  }

  return (
    <>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>I have this problem</h1><div className="muted small">Live field diagnosis (L0 → L3), grounded in this robot&apos;s failure tree and latest inspection. It asks for only the single cheapest check that separates the top hypotheses.</div></div>
        {sessions.length > 0 && (
          <select value={sess?.id ?? ""} onChange={(e) => { setSess(sessions.find((s) => s.id === e.target.value) ?? null); setInc(null); }}>
            <option value="">+ New problem</option>
            {sessions.map((s) => <option key={s.id} value={s.id}>{s.report.slice(0, 50)}</option>)}
          </select>
        )}
      </div>

      <div className="panel">
        {!sess && <div className="row" style={{ marginBottom: 8 }}>{CHIPS.map((c) => <button key={c} className="mini ghost" onClick={() => setText(c)}>{c}</button>)}</div>}
        <div className="row">
          <input type="text" style={{ flex: 1 }} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send()}
            placeholder={sess ? "Answer the evidence request or add what you observed…" : "Describe what's going wrong…"} />
          <label className="ghost mini" style={{ cursor: "pointer", border: "1px solid var(--border)", borderRadius: 7, padding: "6px 10px" }}>
            📷 {photo ? photo.name.slice(0, 18) : "photo"}<input type="file" accept="image/*" hidden onChange={(e) => setPhoto(e.target.files?.[0] ?? null)} />
          </label>
          <button disabled={busy || (!text.trim() && !photo)} onClick={send}>{busy ? <><span className="spin" />Thinking…</> : sess ? "Send" : "Diagnose"}</button>
        </div>
        {err && <p className="err" style={{ marginTop: 8 }}>{err}</p>}
      </div>

      {sess && (
        <div className="chat">
          <div className="muted small" style={{ marginBottom: 6 }}>Problem: <b style={{ color: "var(--fg)" }}>{sess.report}</b></div>
          {sess.turns.map((t, i) => {
            const r = t.result;
            return (
              <div key={i} className="turn pop">
                <div className="you">You: {t.user}{t.photo && <> · 📷 <a href={fileUrl(robot.id, `debug/${t.photo}`)} target="_blank" rel="noreferrer">{t.photo}</a></>}</div>
                <div className="row"><span className="badge b-mode">{r.stage}</span>
                  <span className={`badge ${r.verdict === "confirmed" ? "b-confirmed" : r.verdict === "suspected" ? "b-suspected" : "b-inconclusive"}`}>{r.verdict.replace(/_/g, " ")}</span></div>
                {r.observations.length > 0 && <ul className="small" style={{ margin: "6px 0" }}>{r.observations.map((o, j) => <li key={j}>{o}</li>)}</ul>}
                <table className="small"><tbody>
                  {r.ranked_hypotheses.map((h, j) => (
                    <tr key={j}><td style={{ width: 70 }}><code>{h.failure_mode_id}</code></td><td><b>{h.title}</b><div className="muted">{h.why}</div></td><td style={{ width: 70 }}>{h.confidence}</td></tr>
                  ))}
                </tbody></table>
                {r.evidence_requests.map((e, j) => <div key={j} className="small" style={{ color: "#93c5fd", marginTop: 6 }}>Next check ({e.kind}): {e.ask}</div>)}
                {r.recommended_fix && <div className="small" style={{ color: "#6ee7b7", marginTop: 4 }}>Fix: {r.recommended_fix}</div>}
                {r.safety && <div className="small" style={{ color: "#fbbf24", marginTop: 4 }}>⚠ {r.safety}</div>}
              </div>
            );
          })}
        </div>
      )}

      <div className="alloy-box" style={{ marginTop: 14 }}>
        <div className="row between">
          <div>
            <div className="row"><img src="/alloy-logo.svg" alt="Alloy" className="alloy-logo" /><b>Package this incident for Alloy</b></div>
            <div className="muted small" style={{ marginTop: 4 }}>Builds a real MCAP: robot info, failure tree, validated findings, photo evidence, this debug conversation and any telemetry — and uploads it to your Alloy Storage.</div>
          </div>
          <button className="alloy-btn" disabled={incBusy} onClick={mcap}>{incBusy ? <><span className="spin" />Building…</> : "Build MCAP & send to Alloy"}</button>
        </div>
        {inc && (
          <div className="pop" style={{ marginTop: 10 }}>
            <table className="small"><tbody>
              {Object.entries(inc.topics).map(([t, n]) => <tr key={t}><td><code>{t}</code></td><td style={{ textAlign: "right" }}>{n} msgs</td></tr>)}
            </tbody></table>
            <div className="row" style={{ marginTop: 8 }}>
              <span className="small"><b>{inc.file}</b> · {(inc.bytes / 1024).toFixed(1)} KB · {inc.messages} messages</span>
              <a href={fileUrl(robot.id, `incidents/${inc.file}`)} download><button className="ghost mini">⬇ Download .mcap</button></a>
            </div>
            {inc.alloy && <p className="small" style={{ color: "#6ee7b7" }}>✓ Received by Alloy at <code>{inc.alloy.path}</code>{inc.alloy.app_url && <> · <a href={inc.alloy.app_url} target="_blank" rel="noreferrer">open Alloy ↗</a></>}</p>}
            {inc.alloy_error && <p className="small" style={{ color: "#fbbf24" }}>Not sent to Alloy: {inc.alloy_error}</p>}
          </div>
        )}
      </div>
    </>
  );
}
