"use client";
/**
 * One robot, the same 7-step flow as the demo, but every step is the live system:
 * each pipeline stage is a background job whose events stream in and animate.
 */
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { robotsApi, type Robot } from "@/lib/robots";
import { Onboarding } from "@/components/robot/steps/Onboarding";
import { RealSync } from "@/components/robot/steps/RealSync";
import { FailureMapStep } from "@/components/robot/steps/FailureMap";
import { Diagnose } from "@/components/robot/steps/Diagnose";
import { ForecastStep } from "@/components/robot/steps/Forecast";
import { Debug } from "@/components/robot/steps/Debug";

const STEPS = ["Onboarding", "Real-Sync", "Failure Map", "Diagnose", "Forecast", "I Have This Problem", "Fleet & Alloy"] as const;

export default function RobotPage() {
  const { id } = useParams<{ id: string }>();
  const [robot, setRobot] = useState<Robot | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [step, setStepState] = useState<number | null>(null);

  const refresh = useCallback(() => robotsApi.get(id).then((r) => { setRobot(r); setError(null); return r; }, (e: Error) => { setError(e.message); return null; }), [id]);

  useEffect(() => { refresh(); }, [refresh]);
  // keep polling while anything is in flight so status badges stay live
  useEffect(() => {
    if (!robot || (robot.status !== "onboarding" && !robot.running.length)) return;
    const t = setTimeout(refresh, 2500);
    return () => clearTimeout(t);
  }, [robot, refresh]);

  // initial step from ?step=, else from where the robot is in the flow
  useEffect(() => {
    if (!robot || step !== null) return;
    const q = Number(new URLSearchParams(window.location.search).get("step"));
    const auto = robot.status !== "ready" ? 1 : robot.phase !== "real" ? 2 : robot.artifacts.inspection_report ? 4 : 3;
    setStepState(q >= 1 && q <= 7 ? q : auto);
  }, [robot, step]);

  const setStep = (n: number) => {
    setStepState(n);
    const u = new URL(window.location.href);
    u.searchParams.set("step", String(n));
    window.history.replaceState(null, "", u);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  // Morpheus: blue "simulation" until real photos are synced, then reality
  useEffect(() => {
    const real = robot?.phase === "real";
    document.body.classList.toggle("real", real);
    document.body.classList.toggle("sim", !!robot && !real);
    return () => { document.body.classList.remove("sim", "real"); };
  }, [robot?.phase, robot]);

  if (error && !robot) return <p className="err">{error}</p>;
  if (!robot || step === null) return <p className="muted"><span className="spin" />Loading robot…</p>;

  const running = new Set(robot.running.map((j) => j.kind));
  const reached = [true, robot.status === "ready", !!robot.artifacts.failure_tree, robot.phase === "real", !!robot.artifacts.inspection_report, robot.status === "ready", true];
  const busyStep: Record<string, number> = { onboard: 1, sync: 2, diagnose: 4 };

  return (
    <div className={robot.phase === "real" ? "" : "phase-sim"}>
      <div className="robot-head">
        <div style={{ flex: 1 }}>
          <h1>{robot.name}</h1>
          <div className="meta">{robot.model}{robot.robot_type ? ` · ${robot.robot_type}` : ""}{robot.urdf ? " · URDF twin" : ""}
            {robot.status === "error" && <span className="badge b-confirmed" style={{ marginLeft: 8 }}>onboarding failed</span>}</div>
        </div>
        <Link href="/robots"><button className="ghost mini">← Fleet</button></Link>
      </div>
      <div className="robot-layout">
        <div className="steps">
          {STEPS.map((label, i) => {
            const n = i + 1;
            const live = Object.entries(busyStep).some(([k, s]) => s === n && running.has(k));
            return (
              <button key={label} className={`step${step === n ? " on" : ""}${n < step && reached[i] ? " done" : ""}`} onClick={() => setStep(n)}>
                <span className="n">{n}</span>{label}{live && <i className="dot" />}
              </button>
            );
          })}
        </div>
        <div style={{ minWidth: 0 }}>
          {step === 1 && <Onboarding robot={robot} refresh={refresh} next={() => setStep(2)} />}
          {step === 2 && <RealSync robot={robot} refresh={refresh} next={() => setStep(3)} />}
          {step === 3 && <FailureMapStep robot={robot} next={() => setStep(4)} />}
          {step === 4 && <Diagnose robot={robot} refresh={refresh} next={() => setStep(5)} />}
          {step === 5 && <ForecastStep robot={robot} next={() => setStep(6)} />}
          {step === 6 && <Debug robot={robot} />}
          {step === 7 && <FleetAlloy robot={robot} />}
        </div>
      </div>
    </div>
  );
}

function FleetAlloy({ robot }: { robot: Robot }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [res, setRes] = useState<{ path: string; files: string[]; app_url?: string } | null>(null);
  return (
    <>
      <h1>Fleet &amp; Alloy</h1>
      <p className="muted">Push this robot&apos;s whole bundle (manifest, failure tree, inspection, forecast + a snapshot MCAP) to Alloy, or go back to the fleet.</p>
      <div className="alloy-box row between">
        <div className="row"><img src="/alloy-logo.svg" alt="Alloy" className="alloy-logo" /><span className="muted small">Uses the Alloy key from Settings.</span></div>
        <button className="alloy-btn" disabled={busy} onClick={async () => {
          setBusy(true); setMsg(null); setRes(null);
          try { setRes(await robotsApi.pushBundle(robot.id)); } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
        }}>{busy ? <><span className="spin" />Pushing…</> : "Push robot bundle to Alloy"}</button>
      </div>
      {msg && <p className="err">{msg}</p>}
      {res && <div className="panel pop" style={{ marginTop: 12 }}>✓ Uploaded to Alloy Storage at <code>{res.path}</code> ({res.files.length} files).
        {res.app_url && <> Open <a href={res.app_url} target="_blank" rel="noreferrer">Alloy ↗</a></>}</div>}
      <p style={{ marginTop: 16 }}><Link href="/robots">← All robots</Link></p>
    </>
  );
}
