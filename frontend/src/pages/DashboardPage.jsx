import { useEffect, useState } from "react";
import { api, downloadJson } from "../api/client";

const STATUS_LABELS = [
  ["todo", "To do"],
  ["in_progress", "In progress"],
  ["in_review", "In review"],
  ["done", "Done"],
];

export default function DashboardPage({ project }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [backupError, setBackupError] = useState("");
  const load = () => api(`/api/projects/${project.id}/dashboard`)
    .then(setData)
    .catch((e) => setError(e.message));
  useEffect(() => { load(); }, [project.id]);

  async function backup() {
    setBackupError("");
    try {
      await downloadJson(`/api/projects/${project.id}/backup`, `${project.key}-backup.json`);
    } catch (e) {
      setBackupError(e.message);
    }
  }

  if (error) return <div><h2>Dashboard</h2><p className="error">{error}</p></div>;
  if (!data) return <p className="muted">Loading dashboard...</p>;

  const { sprint, engine, quality, leaks } = data;
  return (
    <div>
      <div className="page-head">
        <h2>{project.key} · Dashboard</h2>
        <span>
          <button className="link" onClick={backup}>Backup JSON</button>
          <button className="link" onClick={load}>Refresh</button>
        </span>
      </div>
      {backupError && <p className="error">{backupError}</p>}
      <div className="dash-grid">
        <section className="panel">
          <h3>Sprint</h3>
          {sprint.active_sprint ? (
            <>
              <p><strong>{sprint.active_sprint.name}</strong> <span className="badge">active</span></p>
              {sprint.active_sprint.goal && <p className="muted">{sprint.active_sprint.goal}</p>}
            </>
          ) : (
            <p className="muted">No active sprint. Showing all project stories.</p>
          )}
          {sprint.total_stories === 0 ? (
            <p className="muted">No stories yet.</p>
          ) : (
            <>
              {STATUS_LABELS.map(([key, label]) => (
                <div className="row" key={key}><span>{label}</span><strong>{sprint.stories_by_status[key] || 0}</strong></div>
              ))}
              <div className="bar" role="progressbar" aria-valuenow={sprint.progress_percent ?? 0} aria-valuemin="0" aria-valuemax="100">
                <div className="bar-fill" style={{ width: `${sprint.progress_percent ?? 0}%` }} />
              </div>
              <p className="muted small">{sprint.done_stories} of {sprint.total_stories} stories done ({sprint.progress_percent}%)</p>
            </>
          )}
        </section>

        <section className="panel">
          <h3>STLC Engine</h3>
          <div className="row"><span>Mode</span><strong>{engine.provider === "llm" ? "LLM failover chain" : "Template (offline)"}</strong></div>
          <div className="row"><span>Last served by</span><strong>{engine.provider_used || "No generation recorded yet"}</strong></div>
          <div className="row"><span>Cases generated</span><strong>{engine.cases_generated}</strong></div>
          <div className="row"><span>Pending review</span><strong>{engine.pending_review}</strong></div>
          <div className="row"><span>Acceptance rate</span>
            <strong>{engine.acceptance_rate === null ? "No reviews yet" : `${engine.acceptance_rate}%`}</strong></div>
        </section>

        <section className="panel">
          <h3>Quality</h3>
          <div className={`gate ${quality.gate === "READY" ? "gate-ready" : "gate-blocked"}`}>
            {quality.gate === "READY" ? "READY TO RELEASE" : "RELEASE BLOCKED"}
          </div>
          <div className="row"><span>Blockers</span><strong>{quality.blocker_count}</strong></div>
          <div className="row"><span>Warnings</span><strong>{quality.warning_count}</strong></div>
          <div className="row"><span>Traceability coverage</span>
            <strong>{quality.coverage_percent === null ? "No stories yet" : `${quality.coverage_percent}%`}</strong></div>
          {quality.stories_total > 0 && (
            <p className="muted small">{quality.stories_covered} of {quality.stories_total} stories have at least one accepted case.</p>
          )}
          {quality.blockers.length > 0 && (
            <ul>{quality.blockers.slice(0, 3).map((b, i) => <li key={i} className="error small">{b}</li>)}</ul>
          )}
        </section>

        <section className="panel">
          <h3>Leaks</h3>
          {leaks.total === 0 ? (
            <p className="muted">No leaks logged. Escaped defects recorded in the Leak Log will show up here.</p>
          ) : (
            <>
              <div className="row"><span>Total leaks</span><strong>{leaks.total}</strong></div>
              <div className="row"><span>This sprint</span>
                <strong>{leaks.current_sprint ? `${leaks.current_sprint.leaks} (${leaks.current_sprint.sprint_name})` : "No active sprint"}</strong></div>
              <div className="row"><span>Top escape phase</span><strong>{leaks.top_escape_phase}</strong></div>
              {Object.entries(leaks.by_escape_phase).map(([phase, count]) => (
                <div className="row" key={phase}><span>{phase}</span><strong>{count}</strong></div>
              ))}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
