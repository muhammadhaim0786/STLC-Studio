import { useEffect, useState } from "react";
import { api } from "../api/client";
import ImportBar from "../components/ImportBar";

export default function SprintsPage({ project, onChanged }) {
  const [sprints, setSprints] = useState([]);
  const [backlog, setBacklog] = useState([]);
  const [name, setName] = useState("");
  const [goal, setGoal] = useState("");
  const [msg, setMsg] = useState("");
  const [error, setError] = useState("");

  const load = () => {
    api(`/api/projects/${project.id}/sprints`).then(setSprints).catch((e) => setError(e.message));
    api(`/api/projects/${project.id}/backlog`).then(setBacklog).catch(() => {});
  };
  useEffect(() => { load(); }, [project.id]);

  async function createSprint(e) {
    e.preventDefault();
    try {
      await api(`/api/projects/${project.id}/sprints`, { method: "POST", body: JSON.stringify({ name, goal }) });
      setName(""); setGoal(""); load();
    } catch (err) { setError(err.message); }
  }

  async function addToSprint(storyId, sprintId) {
    await api(`/api/stories/${storyId}`, { method: "PATCH", body: JSON.stringify({ sprint_id: Number(sprintId) }) });
    load();
  }

  async function start(sprint) {
    setMsg(""); setError("");
    try {
      const r = await api(`/api/sprints/${sprint.id}/start`, { method: "POST" });
      const total = Object.values(r.engine.cases_generated).reduce((a, b) => a + b, 0);
      setMsg(`Sprint started. STLC Engine (${r.engine.provider}) generated ${total} draft case(s) into the review queue.`);
      load(); onChanged && onChanged();
    } catch (err) { setError(err.message); }
  }

  async function complete(sprint) {
    await api(`/api/sprints/${sprint.id}/complete`, { method: "POST" });
    load(); onChanged && onChanged();
  }

  return (
    <div>
      <h2>Sprints and Backlog</h2>
      {msg && <p className="ok">{msg}</p>}
      {error && <p className="error">{error}</p>}
      <form className="inline-form" onSubmit={createSprint}>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Sprint name" required />
        <input value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="Sprint goal" />
        <button type="submit">Create sprint</button>
      </form>
      {sprints.map((s) => (
        <div key={s.id} className="panel">
          <div className="panel-head">
            <strong>{s.name}</strong> <span className="badge">{s.status}</span>
            <span className="muted">{s.goal}</span>
            {s.status === "planned" && <button onClick={() => start(s)}>Start sprint (engine writes cases)</button>}
            {s.status === "active" && <button onClick={() => complete(s)}>Complete sprint</button>}
          </div>
        </div>
      ))}
      <h3>Backlog ({backlog.length})</h3>
      <ImportBar project={project} onImported={load} />
      {backlog.length === 0 && <p className="muted">Backlog is empty. Stories created without a sprint land here.</p>}
      {backlog.map((s) => (
        <div key={s.id} className="row">
          <span>{s.ref} · {s.title} ({s.points} pts)
            {s.external_source && <span className="badge">imported from {s.external_source}</span>}
          </span>
          <select defaultValue="" onChange={(e) => e.target.value && addToSprint(s.id, e.target.value)}>
            <option value="">Add to sprint...</option>
            {sprints.filter((sp) => sp.status !== "completed").map((sp) => (
              <option key={sp.id} value={sp.id}>{sp.name}</option>
            ))}
          </select>
        </div>
      ))}
    </div>
  );
}
