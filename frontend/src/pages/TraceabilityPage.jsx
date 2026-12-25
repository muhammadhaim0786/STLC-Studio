import { useEffect, useState } from "react";
import { api } from "../api/client";

export default function TraceabilityPage({ project }) {
  const [data, setData] = useState(null);
  useEffect(() => { api(`/api/projects/${project.id}/traceability`).then(setData).catch(() => {}); }, [project.id]);
  if (!data) return <p className="muted">Loading traceability...</p>;
  return (
    <div>
      <h2>Traceability Matrix</h2>
      <p className="muted">Every story, its cases, and the latest execution result. A story with no accepted case is a leak waiting to happen.</p>
      <div className="table-wrap">
        <table>
          <thead><tr><th>Story</th><th>Status</th><th>Case</th><th>Review</th><th>Latest result</th></tr></thead>
          <tbody>
            {data.stories.map((s) => (
              s.cases.length === 0 ? (
                <tr key={s.story_ref}><td>{s.story_ref} · {s.story_title}</td><td>{s.story_status}</td>
                  <td colSpan={3}><span className="badge badge-warn">NO CASES</span></td></tr>
              ) : s.cases.map((c, i) => (
                <tr key={`${s.story_ref}-${c.ref}`}>
                  {i === 0 && <td rowSpan={s.cases.length}>{s.story_ref} · {s.story_title}</td>}
                  {i === 0 && <td rowSpan={s.cases.length}>{s.story_status}</td>}
                  <td>{c.ref} · {c.title}</td><td>{c.review_status}</td><td>{c.latest_result || "not run"}</td>
                </tr>
              ))
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
