import { useEffect, useState } from "react";
import { api, setToken } from "../api/client";
import ImportBar from "../components/ImportBar";

const COLUMNS = [
  { id: "todo", label: "To Do" },
  { id: "in_progress", label: "In Progress" },
  { id: "in_review", label: "In Review" },
  { id: "done", label: "Done" },
];

export default function BoardPage({ project, onOpenStory }) {
  const [board, setBoard] = useState(null);
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");

  const load = () => api(`/api/projects/${project.id}/board`).then(setBoard).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [project.id]);

  async function createStory(e) {
    e.preventDefault();
    try {
      await api(`/api/projects/${project.id}/stories`, {
        method: "POST",
        body: JSON.stringify({ title, sprint_id: board?.active_sprint?.id || null }),
      });
      setTitle("");
      load();
    } catch (err) {
      setError(err.message);
    }
  }

  async function onDrop(e, status) {
    const storyId = e.dataTransfer.getData("text/story-id");
    if (!storyId) return;
    await api(`/api/stories/${storyId}`, { method: "PATCH", body: JSON.stringify({ status }) });
    load();
  }

  if (!board) return <p className="muted">Loading board...</p>;
  return (
    <div>
      <div className="page-head">
        <h2>{project.name} Board</h2>
        <span className="muted">
          {board.active_sprint ? `Active sprint: ${board.active_sprint.name}` : "No active sprint, showing all stories"}
        </span>
      </div>
      {error && <p className="error">{error}</p>}
      <form className="inline-form" onSubmit={createStory}>
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="New story title" required />
        <button type="submit">+ Create story</button>
      </form>
      <ImportBar project={project} onImported={load} />
      <div className="board">
        {COLUMNS.map((col) => (
          <section
            key={col.id}
            className="column"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => onDrop(e, col.id)}
          >
            <h3>
              {col.label} ({board.columns[col.id]?.length || 0})
            </h3>
            {(board.columns[col.id] || []).map((s) => (
              <article
                key={s.id}
                className="card"
                draggable
                onDragStart={(e) => e.dataTransfer.setData("text/story-id", String(s.id))}
                onClick={() => onOpenStory(s)}
              >
                <div className="card-ref">{s.ref} · {s.points} pts · {s.priority}</div>
                <div className="card-title">{s.title}</div>
                <div className="card-cases">
                  {s.cases.total === 0
                    ? <span className="badge badge-warn">NO CASES</span>
                    : <span className="badge">{s.cases.accepted}/{s.cases.total} cases accepted</span>}
                  {s.cases.pending > 0 && <span className="badge badge-pending">{s.cases.pending} in review</span>}
                  {s.ambiguities_open > 0 && <span className="badge badge-warn">AMBIGUOUS · {s.ambiguities_open} open</span>}
                </div>
              </article>
            ))}
          </section>
        ))}
      </div>
    </div>
  );
}
