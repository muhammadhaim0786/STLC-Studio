import { useEffect, useState } from "react";
import { api } from "../api/client";

export default function ExecutionPage({ project }) {
  const [sprints, setSprints] = useState([]);
  const [sprintId, setSprintId] = useState("");
  const [runName, setRunName] = useState("Regression run");
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api(`/api/projects/${project.id}/sprints`).then((ss) => {
      setSprints(ss);
      const active = ss.find((s) => s.status === "active") || ss[0];
      if (active) setSprintId(String(active.id));
    }).catch(() => {});
  }, [project.id]);

  async function createRun(e) {
    e.preventDefault();
    setError("");
    try {
      const r = await api(`/api/sprints/${sprintId}/runs`, { method: "POST", body: JSON.stringify({ name: runName }) });
      const full = await api(`/api/runs/${r.id}`);
      setRun(full);
    } catch (err) { setError(err.message); }
  }

  async function setResult(result, status) {
    await api(`/api/runs/${run.id}/results`, {
      method: "POST",
      body: JSON.stringify({ test_case_id: result.test_case_id, status }),
    });
    setRun(await api(`/api/runs/${run.id}`));
  }

  return (
    <div>
      <h2>Test Execution</h2>
      {error && <p className="error">{error}</p>}
      <form className="inline-form" onSubmit={createRun}>
        <select value={sprintId} onChange={(e) => setSprintId(e.target.value)}>
          {sprints.map((s) => <option key={s.id} value={s.id}>{s.name} ({s.status})</option>)}
        </select>
        <input value={runName} onChange={(e) => setRunName(e.target.value)} />
        <button type="submit">Create run from accepted cases</button>
      </form>
      {run && (
        <div>
          <h3>{run.name} · {run.results.length} case(s)</h3>
          {run.results.length === 0 && <p className="muted">No accepted cases in this sprint yet. Review engine drafts first.</p>}
          {run.results.map((r) => (
            <div key={r.id} className="row">
              <span>{r.case_ref} · {r.case_title} <span className="muted">({r.story_ref})</span></span>
              <span className="inline-form">
                <span className="badge">{r.status}</span>
                <button onClick={() => setResult(r, "pass")}>Pass</button>
                <button className="danger" onClick={() => setResult(r, "fail")}>Fail</button>
                <button onClick={() => setResult(r, "blocked")}>Blocked</button>
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
