import { useEffect, useState } from "react";
import { api } from "../api/client";

// Import bar for the board and the backlog (Build 4): set the project's
// GitHub repo (owner/repo, not a secret) and pull open issues in as
// backlog stories from GitHub or Linear. When an integration has no
// credential in Settings, its button is replaced by a connect note.
export default function ImportBar({ project, onImported }) {
  const [status, setStatus] = useState(null);
  const [repo, setRepo] = useState(project.github_repo || "");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  useEffect(() => { setRepo(project.github_repo || ""); }, [project.id, project.github_repo]);
  const loadStatus = () => api("/api/integrations").then(setStatus).catch(() => setStatus([]));
  useEffect(() => { loadStatus(); }, []);

  const connected = (name) => {
    const entry = (status || []).find((s) => s.provider === name);
    return !!(entry && entry.connected);
  };

  async function saveRepo() {
    setError(""); setMsg("");
    try {
      await api(`/api/projects/${project.id}`, {
        method: "PATCH", body: JSON.stringify({ github_repo: repo.trim() }),
      });
      setMsg("Repository saved.");
      onImported && onImported();
    } catch (e) { setError(e.message); }
  }

  async function runImport(source) {
    setBusy(source); setError(""); setMsg("");
    try {
      const r = await api(`/api/projects/${project.id}/integrations/${source}/import`, { method: "POST" });
      setMsg(`Imported ${r.imported} stor${r.imported === 1 ? "y" : "ies"} from ${source === "github" ? "GitHub" : "Linear"}${r.skipped ? `, skipped ${r.skipped} already imported` : ""}.`);
      onImported && onImported();
    } catch (e) { setError(e.message); }
    finally { setBusy(""); }
  }

  return (
    <div className="panel">
      <div className="panel-head"><strong>Import issues</strong></div>
      <div className="row">
        <label className="grow">GitHub repository (owner/repo)
          <input value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="e.g. octocat/hello-world" />
        </label>
        <button type="button" onClick={saveRepo}>Save repo</button>
      </div>
      <div className="row">
        {connected("github")
          ? <button type="button" onClick={() => runImport("github")} disabled={busy === "github"}>
              {busy === "github" ? "Importing..." : "Import from GitHub"}
            </button>
          : <span className="muted">Connect GitHub in Settings to import issues.</span>}
        {connected("linear")
          ? <button type="button" onClick={() => runImport("linear")} disabled={busy === "linear"}>
              {busy === "linear" ? "Importing..." : "Import from Linear"}
            </button>
          : <span className="muted">Connect Linear in Settings to import issues.</span>}
      </div>
      {msg && <p className="ok">{msg}</p>}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
