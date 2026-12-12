"use client";
import dynamic from "next/dynamic";
import { useMemo, useState } from "react";
import { RadialTree } from "@/components/robot/RadialTree";
import { STATUS_COLOR, statusLabel, useArtifact, type FailureTree, type Manifest, type Report, type Robot } from "@/lib/robots";

export const UrdfTwin = dynamic(() => import("@/components/robot/UrdfTwin").then((m) => m.UrdfTwin), {
  ssr: false, loading: () => <div className="twin"><span className="hint"><span className="spin" />Loading 3D…</span></div>,
});

/** URDF link names for a set of catalog part ids (via each part's urdf_link). */
export function linksFor(manifest: Manifest | null, partIds: string[]): string[] {
  if (!manifest) return [];
  const ids = new Set(partIds.flatMap((p) => p.split(/[,\s]+/)).filter(Boolean));
  return manifest.parts_catalog.filter((p) => ids.has(p.id) && p.urdf_link).map((p) => p.urdf_link);
}

export function FailureMapStep({ robot, next }: { robot: Robot; next: () => void }) {
  const { data: tree } = useArtifact<FailureTree>(robot.id, "failure_tree");
  const { data: manifest } = useArtifact<Manifest>(robot.id, "manifest");
  const { data: report } = useArtifact<Report>(robot.id, "inspection_report");
  const [sel, setSel] = useState<string | null>(null);

  const status = useMemo(() => {
    const s: Record<string, string> = {};
    const order = ["confirmed", "suspected", "not_detected", "inconclusive"];
    for (const m of report?.validated_failure_modes ?? []) {
      const prev = s[m.failure_mode_id];
      if (!prev || order.indexOf(m.status) < order.indexOf(prev)) s[m.failure_mode_id] = m.status;
    }
    for (const c of report?.compound_rollups ?? []) s[c.compound_id] = c.risk_level === "critical" || c.risk_level === "high" ? "confirmed" : "suspected";
    return s;
  }, [report]);

  if (!tree) return <div className="empty"><b>No failure tree yet</b>Finish onboarding first.</div>;
  const mode = tree.modes.find((m) => m.id === sel);
  const comp = tree.compounds.find((c) => c.id === sel);
  const finding = report?.validated_failure_modes.find((m) => m.failure_mode_id === sel);
  const parts = mode ? mode.applicable_parts : comp ? tree.modes.filter((m) => comp.referenced_modes.includes(m.id)).flatMap((m) => m.applicable_parts) : [];
  const partNames = manifest?.parts_catalog.filter((p) => parts.includes(p.id)) ?? [];
  const col = STATUS_COLOR[status[sel ?? ""] ?? ""] ?? "#f0883e";

  return (
    <>
      <div className="row between" style={{ marginBottom: 10 }}>
        <div><h1>Failure Map</h1><div className="muted small">{tree.modes.length} failure modes · {tree.compounds.length} compound chains{report ? " · coloured by the latest inspection" : ""}. Click any node.</div></div>
        <button onClick={next}>Next: Diagnose →</button>
      </div>
      <div className="row small" style={{ gap: 14, marginBottom: 8 }}>
        {(["confirmed", "suspected", "not_detected", "inconclusive"] as const).map((s) => (
          <span key={s}><i style={{ display: "inline-block", width: 9, height: 9, borderRadius: "50%", background: STATUS_COLOR[s], marginRight: 5 }} />{statusLabel(s)}</span>
        ))}
      </div>
      <div className="grid2">
        <div className="panel" style={{ margin: 0 }}>
          <RadialTree modes={tree.modes} compounds={tree.compounds} status={status} selected={sel} onSelect={setSel} center={robot.model} />
        </div>
        <div>
          {robot.urdf
            ? <UrdfTwin robotId={robot.id} urdfPath={robot.urdf} highlight={linksFor(manifest, parts)} color={col} flash={!!sel} height={380} />
            : <div className="empty" style={{ marginBottom: 12 }}><b>No URDF for a 3D twin</b>Onboard with a local folder that contains the robot&apos;s URDF to see affected parts flash in 3D.</div>}
          <div className="panel" style={{ marginTop: 12 }}>
            {!sel && <span className="muted">Select a failure mode to see its mechanism, how to detect it, and the parts involved.</span>}
            {mode && <>
              <div className="row"><span className="badge b-mode">{mode.id}</span><b>{mode.title}</b>
                {status[mode.id] && <span className={`badge b-${status[mode.id]}`}>{statusLabel(status[mode.id])}</span>}</div>
              <p className="small">{mode.mechanism}</p>
              <div className="small"><b>Detect with:</b> {mode.detections.map((d) => <code key={d} style={{ marginRight: 4 }} title={tree.detection_modalities[d]}>{d}</code>)}
                <span className="muted"> · photo can {mode.visual_sufficiency === "confirm" ? "confirm" : mode.visual_sufficiency === "suspect" ? "only suggest" : "not show"} it</span></div>
              {mode.visual_cues && <div className="small"><b>Look for:</b> {mode.visual_cues}</div>}
              {mode.false_positive_warnings && <div className="small muted">Don&apos;t confuse with: {mode.false_positive_warnings}</div>}
              {finding && finding.status !== "inconclusive" && <div className="small" style={{ marginTop: 6, color: "#fde68a" }}>Latest inspection: {finding.summary} · ⏱ {finding.time_to_failure_estimate}</div>}
            </>}
            {comp && <>
              <div className="row"><span className="badge b-compound">{comp.id}</span><b>{comp.title}</b></div>
              <p className="small">{comp.why}</p>
              <div className="small">Built from: {comp.referenced_modes.map((m) => <code key={m} style={{ marginRight: 4, cursor: "pointer" }} onClick={() => setSel(m)}>{m}</code>)}</div>
            </>}
            {partNames.length > 0 && <div className="small" style={{ marginTop: 8 }}><b>Parts:</b> {partNames.map((p) => `${p.id} ${p.name}`).join(" · ")}</div>}
          </div>
        </div>
      </div>
    </>
  );
}
