import { useEffect, useState } from "react";
import { api } from "../api/client";

const SEVERITIES = ["critical", "high", "medium", "low"];
const PHASES = [
  { id: "requirements", label: "Requirements" },
  { id: "design", label: "Design" },
  { id: "dev", label: "Development" },
  { id: "test", label: "Test" },
];

function Bar({ value, max }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0;
  return (
    <div className="bar" role="img" aria-label={`${value} of ${max}`}>
      <div className="bar-fill" style={{ width: `${pct}%` }} />
    </div>
  );
}

function Breakdown({ title, data, labels }) {
  const max = Math.max(0, ...Object.values(data));
  return (
    <div className="panel">
      <h3>{title}</h3>
      <table>
        <tbody>
          {Object.entries(data).map(([key, count]) => (
            <tr key={key}>
              <td className="bar-label">{labels[key] || key}</td>
              <td className="bar-cell"><Bar value={count} max={max} /></td>
              <td className="bar-count">{count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function LeaksPage({ project }) {
  const [leaks, setLeaks] = useState([]);
  const [analytics, setAnalytics] = useState(null);
  const [stories, setStories] = useState([]);
  const [sprints, setSprints] = useState([]);
  const [form, setForm] = useState({ title: "", severity: "medium", escape_phase: "test", root_cause: "", story_id: "", sprint_id: "" });
  const [error, setError] = useState("");

  const load = () => {
    api(`/api/projects/${project.id}/leaks`).then(setLeaks).catch((e) => setError(e.message));
    api(`/api/projects/${project.id}/leak-analytics`).then(setAnalytics).catch(() => {});
    api(`/api/projects/${project.id}/stories`).then(setStories).catch(() => {});
    api(`/api/projects/${project.id}/sprints`).then(setSprints).catch(() => {});
  };
  useEffect(() => { load(); }, [project.id]);

  async function submit(e) {
    e.preventDefault();
    setError("");
    try {
      await api(`/api/projects/${project.id}/leaks`, {
        method: "POST",
        body: JSON.stringify({
          title: form.title,
          severity: form.severity,
          escape_phase: form.escape_phase,
          root_cause: form.root_cause,
          story_id: form.story_id ? Number(form.story_id) : null,
          sprint_id: form.sprint_id ? Number(form.sprint_id) : null,
        }),
      });
      setForm({ title: "", severity: "medium", escape_phase: "test", root_cause: "", story_id: "", sprint_id: "" });
      load();
    } catch (err) {
      setError(err.message);
    }
  }

  const phaseLabels = Object.fromEntries(PHASES.map((p) => [p.id, p.label]));

  return (
    <div>
      <h2>Defects / Leak Log</h2>
      <p className="muted">
        A leak is an escaped defect: found in production or by a customer, that testing should
        have caught. Log it, name the phase where it should have been caught, and the pattern
        shows up in the analytics below.
      </p>
      {error && <p className="error">{error}</p>}

      <form className="panel stack" onSubmit={submit}>
        <h3>Log an escaped defect</h3>
        <label>Title<input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} required placeholder="What escaped, in one line" /></label>
        <div className="inline-form">
          <label>Severity
            <select value={form.severity} onChange={(e) => setForm({ ...form, severity: e.target.value })}>
              {SEVERITIES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </label>
          <label>Should have been caught in
            <select value={form.escape_phase} onChange={(e) => setForm({ ...form, escape_phase: e.target.value })}>
              {PHASES.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
            </select>
          </label>
        </div>
        <div className="inline-form">
          <label>Linked story (optional)
            <select value={form.story_id} onChange={(e) => setForm({ ...form, story_id: e.target.value })}>
              <option value="">None</option>
              {stories.map((s) => <option key={s.id} value={s.id}>{s.ref} · {s.title}</option>)}
            </select>
          </label>
          <label>Sprint (optional)
            <select value={form.sprint_id} onChange={(e) => setForm({ ...form, sprint_id: e.target.value })}>
              <option value="">Inherit from story / none</option>
              {sprints.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
        </div>
        <label>Root cause note
          <textarea rows={3} value={form.root_cause} onChange={(e) => setForm({ ...form, root_cause: e.target.value })} placeholder="Why did it escape? Which case or check was missing or weak?" />
        </label>
        <button type="submit">Log leak</button>
      </form>

      <h3>Logged leaks ({leaks.length})</h3>
      {leaks.length === 0 && <p className="muted">No leaks logged yet. That is the goal, and now it is measured.</p>}
      {leaks.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Title</th><th>Severity</th><th>Escape phase</th><th>Story</th><th>Sprint</th><th>Root cause</th></tr>
            </thead>
            <tbody>
              {leaks.map((l) => (
                <tr key={l.id}>
                  <td>{l.title}</td>
                  <td><span className={l.severity === "critical" || l.severity === "high" ? "badge badge-pending" : "badge"}>{l.severity}</span></td>
                  <td>{phaseLabels[l.escape_phase] || l.escape_phase}</td>
                  <td>{l.story_ref || "—"}</td>
                  <td>{l.sprint_name || "—"}</td>
                  <td>{l.root_cause || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3>Leak Analytics</h3>
      {!analytics || analytics.total_leaks === 0 ? (
        <p className="muted">No leak data yet, so no charts. Analytics appear here from the first logged leak, with real counts only.</p>
      ) : (
        <div>
          <div className="stats">
            <div><strong>{analytics.total_leaks}</strong><span>total leaks</span></div>
          </div>
          <Breakdown title="By severity" data={analytics.by_severity} labels={{}} />
          <Breakdown title="By escape phase (where it should have been caught)" data={analytics.by_escape_phase} labels={phaseLabels} />
          <div className="panel">
            <h3>Leakage rate per sprint</h3>
            <p className="muted small">Leaks attributed to the sprint vs defects caught in that sprint's test runs (failed results). A sprint with no defect data shows “no data”, never a fake 0%.</p>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Sprint</th><th>Leaks</th><th>Caught in test</th><th>Total defects</th><th>Leakage rate</th></tr>
                </thead>
                <tbody>
                  {analytics.per_sprint.map((s) => (
                    <tr key={s.sprint_id}>
                      <td>{s.sprint_name}</td>
                      <td>{s.leaks}</td>
                      <td>{s.caught_in_test}</td>
                      <td>{s.total_defects}</td>
                      <td>{s.leakage_rate === null ? "no data" : `${s.leakage_rate}%`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
