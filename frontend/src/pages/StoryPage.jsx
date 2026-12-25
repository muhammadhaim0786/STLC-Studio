import { useEffect, useState } from "react";
import { api, downloadCsv } from "../api/client";

const EVENT_LABELS = {
  created: "Created",
  status_changed: "Status changed",
  sprint_changed: "Moved",
  cases_generated: "Cases generated",
  case_reviewed: "Case reviewed",
};

export default function StoryPage({ story, user, onBack }) {
  const [cases, setCases] = useState([]);
  const [prs, setPrs] = useState(null);
  const [comments, setComments] = useState([]);
  const [activity, setActivity] = useState([]);
  const [commentText, setCommentText] = useState("");
  const [commentError, setCommentError] = useState("");
  const [exportError, setExportError] = useState("");
  const [form, setForm] = useState({ title: story.title, description: story.description || "",
    acceptance_criteria: story.acceptance_criteria || "", priority: story.priority, points: story.points });
  const [msg, setMsg] = useState("");

  const load = () => api(`/api/stories/${story.id}/cases`).then(setCases).catch(() => {});
  useEffect(() => { load(); }, [story.id]);
  const loadPrs = () => api(`/api/stories/${story.id}/pull-requests`).then(setPrs).catch(() => setPrs(null));
  useEffect(() => { loadPrs(); }, [story.id]);
  const loadComments = () => api(`/api/stories/${story.id}/comments`).then(setComments).catch(() => {});
  useEffect(() => { loadComments(); }, [story.id]);
  const loadActivity = () => api(`/api/stories/${story.id}/activity`).then(setActivity).catch(() => {});
  useEffect(() => { loadActivity(); }, [story.id]);

  const canWrite = user && ["admin", "qa_lead", "qa", "dev"].includes(user.role);

  async function addComment(e) {
    e.preventDefault();
    setCommentError("");
    try {
      await api(`/api/stories/${story.id}/comments`, {
        method: "POST", body: JSON.stringify({ body: commentText }),
      });
      setCommentText("");
      loadComments();
      loadActivity();
    } catch (err) { setCommentError(err.message); }
  }

  async function deleteComment(id) {
    setCommentError("");
    try {
      await api(`/api/comments/${id}`, { method: "DELETE" });
      loadComments();
    } catch (err) { setCommentError(err.message); }
  }

  async function exportCsv() {
    setExportError("");
    try {
      await downloadCsv(`/api/stories/${story.id}/cases/export`, `cases-${story.ref}.csv`);
    } catch (e) { setExportError(e.message); }
  }

  async function save(e) {
    e.preventDefault();
    await api(`/api/stories/${story.id}`, { method: "PATCH", body: JSON.stringify(form) });
    setMsg("Saved.");
  }

  return (
    <div>
      <button className="link" onClick={onBack}>← Back to board</button>
      <h2>{story.ref} · {story.title}</h2>
      <form className="stack" onSubmit={save}>
        <label>Title<input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
        <label>Description<textarea rows={3} value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} /></label>
        <label>Acceptance criteria (one per line)
          <textarea rows={4} value={form.acceptance_criteria} onChange={(e) => setForm({ ...form, acceptance_criteria: e.target.value })} /></label>
        <div className="inline-form">
          <label>Priority
            <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
              <option>critical</option><option>high</option><option>medium</option><option>low</option>
            </select></label>
          <label>Points<input type="number" min="0" value={form.points} onChange={(e) => setForm({ ...form, points: Number(e.target.value) })} /></label>
          <button type="submit">Save story</button>
        </div>
      </form>
      {msg && <p className="ok">{msg}</p>}
      <h3>Linked pull requests</h3>
      {prs === null && <p className="muted">Checking GitHub...</p>}
      {prs && !prs.configured && <p className="muted">Connect GitHub in Settings and set the project repository to see pull requests for this story.</p>}
      {prs && prs.configured && prs.error && <p className="error">GitHub unreachable</p>}
      {prs && prs.configured && !prs.error && prs.linked.length === 0 && (
        <p className="muted">No pull requests mention {story.ref} yet. Name the story ref in a PR title or branch to link it.</p>
      )}
      {prs && prs.linked.map((pr) => (
        <div key={pr.number} className="row">
          <span>
            <a href={pr.url} target="_blank" rel="noreferrer">#{pr.number} {pr.title}</a>
            {pr.branch && <span className="muted"> · {pr.branch}</span>}
          </span>
          <span className={pr.state === "merged" ? "badge" : pr.state === "open" ? "badge badge-warn" : "badge badge-pending"}>{pr.state}</span>
        </div>
      ))}
      <h3>Test cases ({cases.length})</h3>
      <div className="inline-form">
        <button type="button" onClick={exportCsv}>Export CSV (accepted cases)</button>
      </div>
      {exportError && <p className="error">{exportError}</p>}
      {cases.length === 0 && <p className="muted">No cases yet. The STLC Engine writes them when the sprint starts.</p>}
      {cases.map((c) => (
        <details key={c.id} className="panel">
          <summary>{c.ref} · {c.title} <span className="badge">{c.review_status}</span> <span className="badge">{c.source}</span></summary>
          <p><strong>Preconditions</strong></p><pre>{c.preconditions}</pre>
          <p><strong>Steps to reproduce</strong></p><pre>{c.steps}</pre>
          <p><strong>Expected results</strong></p><pre>{c.expected_results}</pre>
          <p><strong>Test data</strong></p><pre>{c.test_data}</pre>
        </details>
      ))}
      <h3>Comments ({comments.length})</h3>
      {commentError && <p className="error">{commentError}</p>}
      {comments.length === 0 && <p className="muted">No comments yet.</p>}
      {comments.map((c) => (
        <div key={c.id} className="panel">
          <div className="panel-head">
            <strong>{c.author_name}</strong>
            <span className="muted small">{new Date(c.created_at).toLocaleString()}</span>
            <span className="spacer" />
            {user && (c.author_id === user.id || user.role === "admin") && (
              <button type="button" className="link" onClick={() => deleteComment(c.id)}>Delete</button>
            )}
          </div>
          <p className="comment-body">{c.body}</p>
        </div>
      ))}
      {canWrite ? (
        <form className="stack" onSubmit={addComment}>
          <label>Add a comment
            <textarea rows={3} value={commentText} onChange={(e) => setCommentText(e.target.value)} required /></label>
          <button type="submit">Post comment</button>
        </form>
      ) : (
        <p className="muted">Your role can read comments but not post them.</p>
      )}
      <h3>Activity</h3>
      {activity.length === 0 && <p className="muted">No activity recorded for this story yet.</p>}
      <ul className="trail">
        {activity.map((a) => (
          <li key={a.id}>
            <strong>{EVENT_LABELS[a.event] || a.event}</strong>
            {a.detail && <span> · {a.detail}</span>}
            <div className="muted small">
              {a.actor_name ? `by ${a.actor_name}` : "by the STLC Engine"} · {new Date(a.created_at).toLocaleString()}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
