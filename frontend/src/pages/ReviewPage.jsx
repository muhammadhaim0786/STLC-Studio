import { useEffect, useState } from "react";
import { api, downloadCsv } from "../api/client";

export default function ReviewPage({ project }) {
  const [queue, setQueue] = useState([]);
  const [edits, setEdits] = useState({});
  const [exportError, setExportError] = useState("");

  const load = () => api(`/api/projects/${project.id}/review-queue`).then(setQueue).catch(() => {});
  useEffect(() => { load(); }, [project.id]);

  async function exportCsv() {
    setExportError("");
    try {
      await downloadCsv(`/api/projects/${project.id}/cases/export`, `cases-${project.key}.csv`);
    } catch (e) { setExportError(e.message); }
  }

  async function act(c, review_status) {
    const patch = { review_status };
    if (edits[c.id]) Object.assign(patch, edits[c.id]);
    await api(`/api/cases/${c.id}`, { method: "PATCH", body: JSON.stringify(patch) });
    load();
  }

  function edit(c, field, value) {
    setEdits((prev) => ({ ...prev, [c.id]: { ...(prev[c.id] || {}), [field]: value } }));
  }

  return (
    <div>
      <h2>Case Review Queue</h2>
      <p className="muted">Engine drafts wait here. AI never approves its own work: a human accepts, edits or rejects every case.</p>
      <div className="inline-form">
        <button type="button" onClick={exportCsv}>Export CSV (accepted cases)</button>
      </div>
      {exportError && <p className="error">{exportError}</p>}
      {queue.length === 0 && <p className="ok">Queue is clear. Nothing waiting for review.</p>}
      {queue.map((c) => (
        <div key={c.id} className="panel">
          <div className="panel-head"><strong>{c.ref}</strong> <span className="muted">for {c.story_ref} · {c.story_title}</span></div>
          <label>Title<input defaultValue={c.title} onChange={(e) => edit(c, "title", e.target.value)} /></label>
          <label>Preconditions<textarea rows={2} defaultValue={c.preconditions} onChange={(e) => edit(c, "preconditions", e.target.value)} /></label>
          <label>Steps<textarea rows={4} defaultValue={c.steps} onChange={(e) => edit(c, "steps", e.target.value)} /></label>
          <label>Expected results<textarea rows={4} defaultValue={c.expected_results} onChange={(e) => edit(c, "expected_results", e.target.value)} /></label>
          <label>Test data<textarea rows={2} defaultValue={c.test_data} onChange={(e) => edit(c, "test_data", e.target.value)} /></label>
          <div className="inline-form">
            <button onClick={() => act(c, "accepted")}>Accept{edits[c.id] ? " with edits" : ""}</button>
            <button className="danger" onClick={() => act(c, "rejected")}>Reject</button>
          </div>
        </div>
      ))}
    </div>
  );
}
