"use client";
/** Onboard a robot: by model name (research agents search the web), a local docs/CAD folder, uploaded docs, or any mix. */
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { robotsApi } from "@/lib/robots";

export default function NewRobot() {
  const router = useRouter();
  const [model, setModel] = useState("");
  const [name, setName] = useState("");
  const [folder, setFolder] = useState("");
  const [docs, setDocs] = useState<File[]>([]);
  const [research, setResearch] = useState(true);
  const [deep, setDeep] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hasKey, setHasKey] = useState<boolean | null>(null);

  useEffect(() => {
    document.body.classList.remove("real"); document.body.classList.add("sim");
    api.settings().then((s) => setHasKey(!!s.gemini_api_key), () => setHasKey(null));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    const f = new FormData();
    f.append("model", model.trim());
    f.append("name", name.trim());
    f.append("docs_folder", folder.trim());
    f.append("research", String(research));
    f.append("deep_parts", String(deep));
    docs.forEach((d) => f.append("docs", d));
    try {
      const { robot } = await robotsApi.create(f);
      router.push(`/robots/${robot.id}`);
    } catch (err) { setError((err as Error).message); setBusy(false); }
  }

  return (
    <div className="phase-sim" style={{ maxWidth: 760 }}>
      <h1>Add a robot</h1>
      <p className="muted">Morpheus builds the robot <i>as designed</i> first: its parts, CAD and an exhaustive failure tree. Real photos come later.</p>
      <div className="banner sim">🔷 <span><b>Simulation.</b> Everything in onboarding comes from CAD, datasheets, docs and web research.</span></div>

      {hasKey === false && (
        <p className="err">No Gemini key yet. <Link href="/settings">Add one in Settings</Link> — onboarding runs Gemini agents.</p>
      )}

      <form onSubmit={submit} className="panel" style={{ display: "grid", gap: 14 }}>
        <div className="grid2">
          <label className="field">Robot model
            <input type="text" required minLength={2} placeholder="e.g. SO-101 Follower, UR5e, Unitree Go2" value={model} onChange={(e) => setModel(e.target.value)} />
          </label>
          <label className="field">Nickname (optional)
            <input type="text" placeholder="Lab Arm #1" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
        </div>

        <label className="field">Local folder with docs / CAD (optional)
          <input type="text" placeholder="C:\robots\so101  — a folder on the machine running the API (URDF, STL/STEP, PDFs, READMEs)"
            value={folder} onChange={(e) => setFolder(e.target.value)} />
          <span>Morpheus scans it for URDFs (for a real 3D twin), CAD files, renders and documentation.</span>
        </label>

        <label className="field">Upload documents (optional)
          <input type="file" multiple accept=".pdf,.md,.txt,.html,.yaml,.yml,.json,.csv" onChange={(e) => setDocs(Array.from(e.target.files ?? []))} />
          <span>Datasheets, manuals, BOMs. {docs.length ? `${docs.length} selected.` : ""}</span>
        </label>

        <div className="panel2" style={{ display: "grid", gap: 8 }}>
          <label className="row"><input type="checkbox" checked={research} onChange={(e) => setResearch(e.target.checked)} />
            <span><b>Research agent</b> — search the web for official CAD/URDF repos, datasheets, BOM and known problems</span></label>
          <label className="row"><input type="checkbox" checked={deep} onChange={(e) => setDeep(e.target.checked)} />
            <span><b>Part research agents</b> — spin up parallel agents to research every listed part (specs, limits, known issues)</span></label>
        </div>

        {error && <p className="err">{error}</p>}
        <div className="row">
          <button disabled={busy || model.trim().length < 2}>{busy ? <><span className="spin" />Starting agents…</> : "Ingest from CAD / datasheets / docs"}</button>
          <span className="muted small">Typically 1–3 minutes. You can watch every stage live.</span>
        </div>
      </form>
    </div>
  );
}
