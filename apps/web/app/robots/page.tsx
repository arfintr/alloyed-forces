"use client";
/** Fleet: every robot in this workspace with its health from the latest inspection. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { robotsApi, type Robot } from "@/lib/robots";

export default function Fleet() {
  const [robots, setRobots] = useState<Robot[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    document.body.classList.remove("sim", "real");
    let stop = false;
    const load = () => robotsApi.list().then((r) => { if (!stop) setRobots(r); }, (e: Error) => setError(e.message));
    load();
    const t = setInterval(load, 4000);   // live while robots are onboarding
    return () => { stop = true; clearInterval(t); };
  }, []);

  const f = robots ?? [];
  const sum = (k: keyof Robot["counts"]) => f.reduce((n, r) => n + (r.counts?.[k] ?? 0), 0);

  return (
    <>
      <div className="row between" style={{ marginBottom: 14 }}>
        <div><h1>Fleet</h1><div className="muted">Every robot in this workspace, with health from its latest inspection.</div></div>
        <Link href="/robots/new"><button>+ Add robot</button></Link>
      </div>
      {error && <p className="err">{error}</p>}

      {f.length > 0 && (
        <div className="tiles">
          <div className="tile"><small>Robots</small><b>{f.length}</b> <span className="muted small">{f.filter((r) => r.status !== "ready").length} not ready</span></div>
          <div className="tile"><small>Need attention</small><b style={{ color: "var(--critical)" }}>{f.filter((r) => (r.counts?.confirmed ?? 0) > 0).length}</b></div>
          <div className="tile"><small>Active issues</small><b style={{ color: "var(--high)" }}>{sum("confirmed") + sum("suspected")}</b></div>
          <div className="tile"><small>Photos analysed</small><b>{sum("photos")}</b></div>
        </div>
      )}

      {robots && !f.length && (
        <div className="empty"><b>No robots yet</b>Add one by model name, a local folder of docs/CAD, or both. <Link href="/robots/new">Add a robot →</Link></div>
      )}

      <div className="fleet">
        {f.map((r) => {
          const c = r.counts ?? {};
          const total = Math.max(1, (c.confirmed ?? 0) + (c.suspected ?? 0) + (c.inconclusive ?? 0) + (c.cleared ?? 0));
          const busy = r.running?.length > 0;
          return (
            <Link key={r.id} href={`/robots/${r.id}`} className="robot-card pop">
              <div className="row between">
                <b style={{ fontSize: 15 }}>{r.name}</b>
                <span className={`badge ${r.status === "error" ? "b-confirmed" : busy || r.status === "onboarding" ? "b-suspected" : r.phase === "real" ? "b-ok" : "b-mode"}`}>
                  {r.status === "error" ? "error" : busy ? r.running[0].kind + "…" : r.status === "onboarding" ? "onboarding" : r.phase === "real" ? "synced" : "simulation"}
                </span>
              </div>
              <div className="muted small">{r.model}{r.robot_type ? ` · ${r.robot_type}` : ""}</div>
              <div className="health" title="confirmed / suspected / inconclusive / cleared">
                <i style={{ width: `${(c.confirmed ?? 0) / total * 100}%`, background: "var(--critical)" }} />
                <i style={{ width: `${(c.suspected ?? 0) / total * 100}%`, background: "var(--high)" }} />
                <i style={{ width: `${(c.inconclusive ?? 0) / total * 100}%`, background: "#475569" }} />
                <i style={{ width: `${(c.cleared ?? 0) / total * 100}%`, background: "var(--ok)" }} />
              </div>
              <div className="small muted">
                {c.parts ?? 0} parts · {c.modes ?? 0} failure modes · {c.photos ?? 0} photos
                {" · "}<b style={{ color: "var(--critical)" }}>{c.confirmed ?? 0}</b> confirmed · <b style={{ color: "var(--high)" }}>{c.suspected ?? 0}</b> suspected
              </div>
              {r.top_priority && <div className="small" style={{ color: "#fde68a", marginTop: 6 }}>Top risk: {r.top_priority}</div>}
            </Link>
          );
        })}
      </div>
    </>
  );
}
