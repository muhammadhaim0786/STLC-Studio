import { useEffect, useState } from "react";
import { api } from "../api/client";

const CATEGORY_LABELS = {
  missing_actor: "Missing actor",
  vague_term: "Vague wording",
  no_measurable_outcome: "No measurable outcome",
  contradiction: "Contradiction",
};

export default function InboxPage({ project }) {
  const [items, setItems] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [error, setError] = useState("");

  const load = () => api(`/api/projects/${project.id}/ambiguities`).then(setItems).catch((e) => setError(e.message));
  useEffect(() => { load(); }, [project.id]);

  async function act(item, action) {
    setError("");
    try {
      await api(`/api/ambiguities/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({ action, answer: drafts[item.id] || "" }),
      });
      load();
    } catch (e) {
      setError(e.message);
    }
  }

  const open = items.filter((i) => i.status === "open");
  const resolved = items.filter((i) => i.status !== "open");

  function renderItem(item) {
    return (
      <div key={item.id} className="panel">
        <div className="panel-head">
          <strong>{item.story_ref}</strong>
          <span className="muted">{item.story_title}</span>
          <span className="badge badge-warn">{CATEGORY_LABELS[item.category] || item.category}</span>
          {item.status !== "open" && <span className="badge">{item.status}</span>}
        </div>
        <p className="criterion">“{item.criterion_text}”</p>
        <p><strong>Engine asks:</strong> {item.question}</p>
        {item.status === "open" ? (
          <div>
            <label>Your clarification
              <textarea
                rows={2}
                value={drafts[item.id] || ""}
                onChange={(e) => setDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))}
                placeholder="Write the clarified, testable wording or note"
              />
            </label>
            <div className="inline-form">
              <button onClick={() => act(item, "answer")}>Answer / clarify</button>
              <button className="danger" onClick={() => act(item, "dismiss")}>Dismiss</button>
            </div>
          </div>
        ) : (
          item.answer && <p className="muted"><strong>Note:</strong> {item.answer}</p>
        )}
      </div>
    );
  }

  return (
    <div>
      <h2>Ambiguity Inbox</h2>
      <p className="muted">
        When a sprint starts, the engine flags acceptance criteria that are unclear or untestable.
        A human answers with a clarification or dismisses the flag. The engine never resolves its own flags.
      </p>
      {error && <p className="error">{error}</p>}
      {items.length === 0 && <p className="ok">Inbox zero. No criteria have been flagged in this project yet.</p>}
      {items.length > 0 && open.length === 0 && <p className="ok">All flags resolved. Nothing waiting.</p>}
      {open.map(renderItem)}
      {resolved.length > 0 && <h3>Resolved</h3>}
      {resolved.map(renderItem)}
    </div>
  );
}
