"use client";
import { SEV_COLOR, useArtifact, type Forecast, type Report, type Robot } from "@/lib/robots";

const COLS = [
  { max: 1, title: "Within 1 hour of use", when: "before next use", c: "#ef4444" },
  { max: 5, title: "1–5 hours", when: "≈ this week at 1–2 h/day", c: "#f97316" },
  { max: 50, title: "5–50 hours", when: "≈ this month", c: "#eab308" },
  { max: Infinity, title: "50+ hours", when: "later", c: "#38bdf8" },
];
const WHEN = [["today", "Before next use", "#ef4444"], ["weekly", "Weekly", "#f97316"], ["monthly", "Monthly", "#eab308"]] as const;

export function ForecastStep({ robot, next }: { robot: Robot; next: () => void }) {
  const { data: report } = useArtifact<Report>(robot.id, "inspection_report");
  const { data: fc } = useArtifact<Forecast>(robot.id, "forecast");
  if (!report) return <div className="empty"><b>No forecast yet</b>Run a diagnosis first; the forecast is generated from it.</div>;
  const active = report.validated_failure_modes.filter((m) => m.status === "confirmed" || m.status === "suspected")
    .sort((a, b) => a.ttf_hours_min - b.ttf_hours_min || a.priority_rank - b.priority_rank);
  const cols = COLS.map((c, i) => ({ ...c, items: active.filter((m) => m.ttf_hours_min <= c.max && (i === 0 || m.ttf_hours_min > COLS[i - 1].max)) }));

  return (
    <>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>Forecast &amp; design feedback</h1><div className="muted small">What will fail, when (hours of use), what to do before then, and what to change in the next revision.</div></div>
        <button onClick={next}>Next: I have this problem →</button>
      </div>
      <div className="panel">
        <div className="tl">
          {cols.map((c) => (
            <div key={c.title} className="tl-col" style={{ ["--c" as string]: c.c }}>
              <h3 style={{ margin: 0 }}>{c.title}</h3>
              <div className="when">{c.when} · {c.items.length} predicted</div>
              <div className="list">
                {c.items.map((m, i) => (
                  <div key={m.priority_rank} className="fcard pop" style={{ ["--c" as string]: SEV_COLOR[m.severity], animationDelay: `${i * 70}ms`, cursor: "default" }}>
                    <div className="t" style={{ marginTop: 0 }}>{fc?.consequences?.[m.failure_mode_id] || m.failure_mode_title}</div>
                    <div className="small muted"><code>{m.failure_mode_id}</code> {m.part_id} <span style={{ color: "#fde68a", float: "right" }}>≥ {m.ttf_hours_min} h</span></div>
                  </div>
                ))}
                {!c.items.length && <span className="muted small">nothing predicted</span>}
              </div>
            </div>
          ))}
        </div>
      </div>
      <div className="grid2">
        <div className="panel">
          <h2>🔧 Predictive maintenance plan</h2>
          {fc ? WHEN.map(([k, label, color]) => {
            const items = fc.maintenance.filter((m) => m.when === k);
            return items.length ? (
              <div key={k} style={{ marginBottom: 10 }}>
                <h3>{label} <span className="badge" style={{ background: `${color}33`, color }}>{k}</span></h3>
                {items.map((m, i) => <label key={i} className="row small pop" style={{ alignItems: "flex-start", margin: "4px 0" }}><input type="checkbox" style={{ width: "auto" }} />
                  <span style={{ flex: 1 }}>{m.action}</span>{m.modes.map((x) => <code key={x}>{x}</code>)}</label>)}
              </div>
            ) : null;
          }) : <span className="muted small">Generated at the end of each diagnosis.</span>}
        </div>
        <div className="panel">
          <h2>📐 Design feedback for the next revision</h2>
          {(fc?.design_feedback ?? []).map((d, i) => (
            <div key={i} className="card pop" style={{ marginBottom: 8 }}>
              <b>{d.fix}</b><div className="muted small">{d.why}</div>
              <div style={{ marginTop: 4 }}>{d.modes.map((x) => <code key={x} style={{ marginRight: 4 }}>{x}</code>)}</div>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
