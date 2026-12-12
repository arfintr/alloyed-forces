"use client";
/**
 * Workspace settings: share link + every API key the app uses (Gemini, Alloy, Antioch) and model choice.
 * Keys are verified on save, stored only in this workspace on the API server, and only ever shown masked.
 */
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { robotsApi } from "@/lib/robots";
import { useApi } from "@/lib/useApi";
import { resetWorkspace, shareLink } from "@/lib/workspace";

type KeyField = "gemini_api_key" | "alloy_api_key" | "antioch_api_key";

function KeyForm({ field, label, placeholder, current, help, onSaved }: {
  field: KeyField; label: string; placeholder: string; current: string | null | undefined; help: React.ReactNode; onSaved: () => void;
}) {
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  async function save(v: string) {
    setBusy(true); setMsg(null);
    try {
      await api.updateSettings({ [field]: v });
      setValue("");
      setMsg(v ? `${label} key verified and saved.` : `${label} key removed.`);
      onSaved();
    } catch (e) { setMsg((e as Error).message); }
    finally { setBusy(false); }
  }
  return (
    <div className="panel">
      <h2>{label}</h2>
      <p className="muted small">{help}</p>
      <p className="small">Current key: {current ? <code>{current}</code> : <span className="muted">none</span>}</p>
      <form onSubmit={(e) => { e.preventDefault(); save(value.trim()); }} className="row">
        <input type="password" autoComplete="off" placeholder={placeholder} value={value} onChange={(e) => setValue(e.target.value)} style={{ flex: 1 }} />
        <button disabled={busy || !value.trim()}>{busy ? "Checking…" : "Save key"}</button>
        {current && <button type="button" className="ghost" disabled={busy} onClick={() => save("")}>Remove</button>}
      </form>
      {msg && <p className="muted small">{msg}</p>}
    </div>
  );
}

export default function Settings() {
  const { data, error, reload } = useApi(api.settings);
  const [link, setLink] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const [modelMsg, setModelMsg] = useState<string | null>(null);

  useEffect(() => { setLink(shareLink()); document.body.classList.remove("sim", "real"); }, []);
  useEffect(() => {
    if (data?.gemini_api_key) robotsApi.geminiModels().then(setModels, (e: Error) => setModelMsg(e.message));
  }, [data?.gemini_api_key]);

  async function setModel(field: "gemini_model" | "gemini_research_model", v: string) {
    setModelMsg(null);
    try { await api.updateSettings({ [field]: v }); reload(); setModelMsg("Saved."); }
    catch (e) { setModelMsg((e as Error).message); }
  }

  return (
    <div style={{ maxWidth: 820 }}>
      <h1>Settings &amp; keys</h1>
      <p className="muted">Keys live only in this workspace on the API server (in its local database, never in the repo) and are shown masked.</p>
      {error && <p className="err">{error}</p>}

      <KeyForm field="gemini_api_key" label="Gemini" placeholder="AIza…" current={data?.gemini_api_key} onSaved={reload}
        help={<>Powers every agent: research with Google Search, parts catalog, failure tree, photo tagging, inspection, live debug.
          Create one at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noreferrer">Google AI Studio</a>.</>} />

      {data?.gemini_api_key && (
        <div className="panel">
          <h2>Gemini models</h2>
          <div className="grid2">
            <label className="field">Vision &amp; reasoning model
              <select value={data.gemini_model} onChange={(e) => setModel("gemini_model", e.target.value)}>
                {[data.gemini_model, ...models.filter((m) => m !== data.gemini_model)].map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
            <label className="field">Research model (with Google Search)
              <select value={data.gemini_research_model} onChange={(e) => setModel("gemini_research_model", e.target.value)}>
                {[data.gemini_research_model, ...models.filter((m) => m !== data.gemini_research_model)].map((m) => <option key={m}>{m}</option>)}
              </select>
            </label>
          </div>
          {modelMsg && <p className="muted small">{modelMsg}</p>}
        </div>
      )}

      <KeyForm field="alloy_api_key" label="Alloy" placeholder="ak_…" current={data?.alloy_api_key} onSaved={reload}
        help={<>Create a key in Alloy: <b>Storage → Data → API keys</b>. Incident MCAPs and robot snapshots upload to your Alloy Storage under <code>alloyed-forces/&lt;robot&gt;/</code>.</>} />

      <KeyForm field="antioch_api_key" label="Antioch" placeholder="key" current={data?.antioch_api_key} onSaved={reload}
        help="Optional. For pushing robots to Antioch simulation (integration in progress)." />

      <div className="panel">
        <h2>Your workspace</h2>
        <p className="muted small">
          There are no accounts. Your robots live in a private workspace tied to this browser. Open this link elsewhere to share it.
          <strong> Anyone with the link has full access,</strong> including using your saved keys.
        </p>
        <div className="row">
          <input readOnly value={link} style={{ flex: 1 }} onFocus={(e) => e.target.select()} />
          <button onClick={() => navigator.clipboard.writeText(link)}>Copy</button>
        </div>
        <p className="small"><a href="#" onClick={(e) => {
          e.preventDefault();
          if (confirm("Start a fresh, empty workspace on this browser? You can only get back to the current one with its share link.")) {
            resetWorkspace(); window.location.href = "/robots";
          }
        }}>Start a new workspace</a></p>
      </div>
    </div>
  );
}
