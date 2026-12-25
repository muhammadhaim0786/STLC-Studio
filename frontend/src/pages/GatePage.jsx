import { useEffect, useState } from "react";
import { api } from "../api/client";

export default function GatePage({ project }) {
  const [gate, setGate] = useState(null);
  const load = () => api(`/api/projects/${project.id}/gate`).then(setGate).catch(() => {});
  useEffect(() => { load(); }, [project.id]);
  if (!gate) return <p className="muted">Loading release gate...</p>;
  return (
    <div>
      <h2>Release Gate</h2>
      <div className={`gate ${gate.gate === "READY" ? "gate-ready" : "gate-blocked"}`}>
        {gate.gate === "READY" ? "READY TO RELEASE" : "RELEASE BLOCKED"}
      </div>
      <div className="stats">
        <div><strong>{gate.stats.stories}</strong><span>stories</span></div>
        <div><strong>{gate.stats.cases_accepted}/{gate.stats.cases_total}</strong><span>cases accepted</span></div>
        <div><strong>{gate.stats.passed}</strong><span>passed</span></div>
        <div><strong>{gate.stats.failed}</strong><span>failed</span></div>
        <div><strong>{gate.stats.not_run}</strong><span>not run</span></div>
        <div><strong>{gate.stats.cases_pending_review}</strong><span>pending review</span></div>
      </div>
      {gate.blockers.length > 0 && (<><h3>Blockers</h3><ul>{gate.blockers.map((b, i) => <li key={i} className="error">{b}</li>)}</ul></>)}
      {gate.warnings.length > 0 && (<><h3>Warnings</h3><ul>{gate.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></>)}
      <button onClick={load}>Refresh gate</button>
    </div>
  );
}
