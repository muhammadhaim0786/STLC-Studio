import { useEffect, useState } from "react";
import { api } from "../api/client";

export default function SettingsPage({ user }) {
  const [engine, setEngine] = useState(null);
  const [data, setData] = useState(null);       // GET /api/settings/providers
  const [error, setError] = useState("");
  const [keyInputs, setKeyInputs] = useState({});
  const [showKeys, setShowKeys] = useState({});
  const [clearIds, setClearIds] = useState([]);
  const [modelInputs, setModelInputs] = useState({});
  const [initialModels, setInitialModels] = useState({});
  const [chainOrder, setChainOrder] = useState([]);
  const [testState, setTestState] = useState({});
  const [saveMsg, setSaveMsg] = useState("");
  const [saveError, setSaveError] = useState("");
  const [saving, setSaving] = useState(false);
  // Integrations (Build 4): GitHub token + Linear API key / team id
  const [intData, setIntData] = useState(null);
  const [ghInput, setGhInput] = useState("");
  const [ghShow, setGhShow] = useState(false);
  const [ghClear, setGhClear] = useState(false);
  const [linInput, setLinInput] = useState("");
  const [linShow, setLinShow] = useState(false);
  const [linClear, setLinClear] = useState(false);
  const [teamInput, setTeamInput] = useState("");
  const [teamInitial, setTeamInitial] = useState("");
  const [intTest, setIntTest] = useState({});
  const [intMsg, setIntMsg] = useState("");
  const [intError, setIntError] = useState("");
  const [intSaving, setIntSaving] = useState(false);
  // Team management (Build 5): admin role only
  const isAdmin = user?.role === "admin";
  const [team, setTeam] = useState(null);
  // Audit trail (Build 6): admin role only
  const [audit, setAudit] = useState(null);
  const [teamForm, setTeamForm] = useState({ name: "", email: "", password: "", role: "qa" });
  const [teamMsg, setTeamMsg] = useState("");
  const [teamError, setTeamError] = useState("");
  const [teamSaving, setTeamSaving] = useState(false);

  function applyProviders(fresh) {
    setData(fresh);
    const models = {};
    fresh.providers.forEach((p) => { models[p.id] = p.model; });
    setModelInputs(models);
    setInitialModels(models);
    setChainOrder(fresh.chain);
    setKeyInputs({});
    setClearIds([]);
    setTestState({});
  }

  function applyIntegrations(fresh) {
    setIntData(fresh);
    setTeamInput(fresh.linear.team_id || "");
    setTeamInitial(fresh.linear.team_id || "");
    setGhInput(""); setGhClear(false);
    setLinInput(""); setLinClear(false);
  }

  function loadAll() {
    api("/api/settings/engine").then(setEngine).catch((e) => setError(e.message));
    api("/api/settings/providers").then(applyProviders).catch((e) => setError(e.message));
    api("/api/settings/integrations").then(applyIntegrations).catch(() => {});
    if (isAdmin) {
      api("/api/users").then(setTeam).catch(() => {});
      api("/api/audit?limit=100").then(setAudit).catch(() => {});
    }
  }
  useEffect(() => { loadAll(); }, []);

  async function createTeamUser(e) {
    e.preventDefault();
    setTeamMsg(""); setTeamError(""); setTeamSaving(true);
    try {
      await api("/api/users", { method: "POST", body: JSON.stringify(teamForm) });
      setTeamForm({ name: "", email: "", password: "", role: "qa" });
      setTeam(await api("/api/users"));
      setTeamMsg("User created. Share the temporary password with them directly; it is never shown again.");
    } catch (err) {
      setTeamError(err.message);
    } finally {
      setTeamSaving(false);
    }
  }

  async function updateTeamUser(id, patch) {
    setTeamMsg(""); setTeamError("");
    try {
      await api(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify(patch) });
      setTeam(await api("/api/users"));
    } catch (err) {
      setTeamError(err.message);
    }
  }

  async function testIntegration(kind) {
    setIntTest((s) => ({ ...s, [kind]: { busy: true, msg: "" } }));
    const typed = kind === "github" ? ghInput.trim() : linInput.trim();
    try {
      const r = await api(`/api/settings/integrations/${kind}/test`, {
        method: "POST",
        body: JSON.stringify({ secret: typed || undefined }),
      });
      const who = kind === "github" ? (r.login || r.name) : (r.name || r.email);
      setIntTest((s) => ({
        ...s,
        [kind]: { busy: false, ok: r.ok, msg: r.ok ? `Works${who ? ` (${who})` : ""}` : r.error },
      }));
    } catch (e) {
      setIntTest((s) => ({ ...s, [kind]: { busy: false, ok: false, msg: e.message } }));
    }
  }

  async function saveIntegrations() {
    setIntMsg(""); setIntError(""); setIntSaving(true);
    const body = {};
    if (ghClear) body.github_token = null;
    else if (ghInput.trim()) body.github_token = ghInput.trim();
    if (linClear) body.linear_api_key = null;
    else if (linInput.trim()) body.linear_api_key = linInput.trim();
    if (teamInput !== teamInitial) body.team_id = teamInput.trim();
    try {
      const fresh = await api("/api/settings/integrations", {
        method: "PUT", body: JSON.stringify(body),
      });
      applyIntegrations(fresh);
      setIntMsg("Integration settings saved. They take effect immediately.");
    } catch (e) {
      setIntError(e.message);
    } finally {
      setIntSaving(false);
    }
  }

  if (error) return <div><h2>Settings</h2><p className="error">{error}</p></div>;
  if (!data || !engine) return <p className="muted">Loading settings...</p>;

  const byId = {};
  data.providers.forEach((p) => { byId[p.id] = p; });
  const ordered = chainOrder.map((id) => byId[id]).filter(Boolean);

  const anyKey = data.providers.some(
    (p) => (keyInputs[p.id] || "").trim() || (p.configured && !clearIds.includes(p.id))
  );

  function move(id, dir) {
    setChainOrder((prev) => {
      const i = prev.indexOf(id);
      const j = i + dir;
      if (i < 0 || j < 0 || j >= prev.length) return prev;
      const next = [...prev];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  }

  async function testProvider(p) {
    setTestState((s) => ({ ...s, [p.id]: { busy: true, msg: "" } }));
    try {
      const r = await api("/api/settings/providers/test", {
        method: "POST",
        body: JSON.stringify({
          provider: p.id,
          api_key: (keyInputs[p.id] || "").trim() || undefined,
          model: (modelInputs[p.id] || "").trim() || undefined,
        }),
      });
      setTestState((s) => ({
        ...s,
        [p.id]: { busy: false, ok: r.ok, msg: r.ok ? `Works (${r.model})` : r.error },
      }));
    } catch (e) {
      setTestState((s) => ({ ...s, [p.id]: { busy: false, ok: false, msg: e.message } }));
    }
  }

  async function save() {
    setSaveMsg("");
    setSaveError("");
    if (!anyKey) {
      setSaveError("At least one API key is required: paste a key for at least one provider.");
      return;
    }
    const keys = {};
    data.providers.forEach((p) => {
      if (clearIds.includes(p.id)) keys[p.id] = null;
      else if ((keyInputs[p.id] || "").trim()) keys[p.id] = keyInputs[p.id].trim();
    });
    const models = {};
    data.providers.forEach((p) => {
      if ((modelInputs[p.id] || "") !== (initialModels[p.id] || "")) {
        models[p.id] = (modelInputs[p.id] || "").trim();
      }
    });
    setSaving(true);
    try {
      const fresh = await api("/api/settings/providers", {
        method: "PUT",
        body: JSON.stringify({ keys, models, chain: chainOrder }),
      });
      applyProviders(fresh);
      const eng = await api("/api/settings/engine").catch(() => null);
      if (eng) setEngine(eng);
      const names = fresh.active_chain.map(
        (id) => (fresh.providers.find((p) => p.id === id) || {}).name || id
      );
      setSaveMsg(fresh.ai_enabled
        ? `Saved. AI engine is on. Failover chain: ${names.join(" → ")} → template fallback.`
        : "Saved. AI engine is still off: no provider has a key.");
      window.dispatchEvent(new Event("stlc-ai-config"));
    } catch (e) {
      setSaveError(e.message);
    } finally {
      setSaving(false);
    }
  }

  const s = engine.stats;
  return (
    <div>
      <h2>Settings</h2>

      <h3>AI Providers</h3>
      <p className="muted">
        Add at least one API key to switch the AI engine on. On every generation the engine
        tries the configured providers in chain order and moves to the next one whenever a
        provider errors, times out or returns unusable output. If the whole chain fails, the
        offline template provider takes over. Keys are saved to the server .env file and take
        effect immediately, with no restart. Stored keys are never shown back.
      </p>

      {ordered.map((p, idx) => {
        const t = testState[p.id] || {};
        const willClear = clearIds.includes(p.id);
        return (
          <div className="panel" key={p.id}>
            <div className="panel-head">
              <strong>{idx + 1}. {p.name}</strong>
              {p.configured && !willClear && <span className="badge">Configured</span>}
              {willClear && <span className="badge badge-pending">Key will be removed on save</span>}
              {!p.configured && <span className="badge badge-warn">Not configured</span>}
              <span className="spacer" />
              <button type="button" className="link" onClick={() => move(p.id, -1)} disabled={idx === 0}>↑ Move up</button>
              <button type="button" className="link" onClick={() => move(p.id, 1)} disabled={idx === ordered.length - 1}>↓ Move down</button>
            </div>
            <div className="row">
              <label className="grow">API key
                <input
                  type={showKeys[p.id] ? "text" : "password"}
                  value={keyInputs[p.id] || ""}
                  onChange={(e) => setKeyInputs((k) => ({ ...k, [p.id]: e.target.value }))}
                  placeholder={p.configured ? "Stored (hidden) — type to replace" : `Paste your ${p.name} API key`}
                  autoComplete="off"
                />
              </label>
              <button type="button" onClick={() => setShowKeys((v) => ({ ...v, [p.id]: !v[p.id] }))}>
                {showKeys[p.id] ? "Hide" : "Show"}
              </button>
              {p.configured && (
                <button
                  type="button"
                  className="danger"
                  onClick={() => setClearIds((c) => willClear ? c.filter((x) => x !== p.id) : [...c, p.id])}
                >
                  {willClear ? "Undo clear" : "Clear key"}
                </button>
              )}
              <button type="button" onClick={() => testProvider(p)} disabled={t.busy}>
                {t.busy ? "Testing..." : "Test"}
              </button>
            </div>
            <div className="row">
              <label className="grow">Model
                <input
                  value={modelInputs[p.id] || ""}
                  onChange={(e) => setModelInputs((m) => ({ ...m, [p.id]: e.target.value }))}
                  placeholder={p.default_model}
                />
              </label>
              <span className="muted small">Default: {p.default_model} · {p.base_url}</span>
            </div>
            {t.msg && <p className={t.ok ? "ok" : "error"}>{t.msg}</p>}
          </div>
        );
      })}

      {saveError && <p className="error">{saveError}</p>}
      {saveMsg && <p className="ok">{saveMsg}</p>}
      <button onClick={save} disabled={saving}>{saving ? "Saving..." : "Save provider settings"}</button>
      <p className="muted small">
        Chain in use after save: {data.active_chain.length
          ? data.active_chain.map((id) => (byId[id] || {}).name || id).join(" → ") + " → template fallback"
          : "none yet (template provider only)"}
      </p>

      {intData && (
        <>
          <h3>Integrations</h3>
          <p className="muted">
            Connect GitHub and Linear to import open issues as backlog stories. Credentials are
            saved to the server .env file and take effect immediately. Stored secrets are never
            shown back.
          </p>

          <div className="panel">
            <div className="panel-head">
              <strong>GitHub</strong>
              {intData.github.configured && !ghClear && <span className="badge">Configured</span>}
              {ghClear && <span className="badge badge-pending">Token will be removed on save</span>}
              {!intData.github.configured && <span className="badge badge-warn">Not configured</span>}
            </div>
            <div className="row">
              <label className="grow">Personal access token
                <input
                  type={ghShow ? "text" : "password"}
                  value={ghInput}
                  onChange={(e) => setGhInput(e.target.value)}
                  placeholder={intData.github.configured ? "Stored (hidden) — type to replace" : "Paste a GitHub personal access token"}
                  autoComplete="off"
                />
              </label>
              <button type="button" onClick={() => setGhShow((v) => !v)}>{ghShow ? "Hide" : "Show"}</button>
              {intData.github.configured && (
                <button type="button" className="danger" onClick={() => setGhClear((c) => !c)}>
                  {ghClear ? "Undo clear" : "Clear token"}
                </button>
              )}
              <button type="button" onClick={() => testIntegration("github")} disabled={(intTest.github || {}).busy}>
                {(intTest.github || {}).busy ? "Testing..." : "Test"}
              </button>
            </div>
            <p className="muted small">Used for issue import and pull-request linking. Each project sets its own repository (owner/repo) on the board.</p>
            {intTest.github && intTest.github.msg && <p className={intTest.github.ok ? "ok" : "error"}>{intTest.github.msg}</p>}
          </div>

          <div className="panel">
            <div className="panel-head">
              <strong>Linear</strong>
              {intData.linear.configured && !linClear && <span className="badge">Configured</span>}
              {linClear && <span className="badge badge-pending">Key will be removed on save</span>}
              {!intData.linear.configured && <span className="badge badge-warn">Not configured</span>}
            </div>
            <div className="row">
              <label className="grow">API key
                <input
                  type={linShow ? "text" : "password"}
                  value={linInput}
                  onChange={(e) => setLinInput(e.target.value)}
                  placeholder={intData.linear.configured ? "Stored (hidden) — type to replace" : "Paste your Linear API key"}
                  autoComplete="off"
                />
              </label>
              <button type="button" onClick={() => setLinShow((v) => !v)}>{linShow ? "Hide" : "Show"}</button>
              {intData.linear.configured && (
                <button type="button" className="danger" onClick={() => setLinClear((c) => !c)}>
                  {linClear ? "Undo clear" : "Clear key"}
                </button>
              )}
              <button type="button" onClick={() => testIntegration("linear")} disabled={(intTest.linear || {}).busy}>
                {(intTest.linear || {}).busy ? "Testing..." : "Test"}
              </button>
            </div>
            <div className="row">
              <label className="grow">Team ID (optional)
                <input
                  value={teamInput}
                  onChange={(e) => setTeamInput(e.target.value)}
                  placeholder="Import this team's issues; empty = issues assigned to you"
                />
              </label>
            </div>
            {intTest.linear && intTest.linear.msg && <p className={intTest.linear.ok ? "ok" : "error"}>{intTest.linear.msg}</p>}
          </div>

          {intError && <p className="error">{intError}</p>}
          {intMsg && <p className="ok">{intMsg}</p>}
          <button onClick={saveIntegrations} disabled={intSaving}>
            {intSaving ? "Saving..." : "Save integration settings"}
          </button>
        </>
      )}

      {isAdmin && team && (
        <>
          <h3>Team</h3>
          <p className="muted">
            Workspace users and their roles. Deactivated users cannot sign in. The last
            active admin can never be deactivated or demoted, so the workspace always
            keeps an administrator.
          </p>
          {team.map((u) => (
            <div className="row" key={u.id}>
              <span>
                <strong>{u.name}</strong> · {u.email}
                {!u.is_active && <span className="badge badge-pending">deactivated</span>}
              </span>
              <select
                aria-label={`Role for ${u.email}`}
                value={u.role}
                onChange={(e) => updateTeamUser(u.id, { role: e.target.value })}
              >
                <option value="admin">admin</option>
                <option value="qa_lead">qa_lead</option>
                <option value="qa">qa</option>
                <option value="viewer">viewer</option>
              </select>
              <button
                type="button"
                className={u.is_active ? "danger" : ""}
                onClick={() => updateTeamUser(u.id, { is_active: !u.is_active })}
              >
                {u.is_active ? "Deactivate" : "Reactivate"}
              </button>
            </div>
          ))}
          <form className="stack" onSubmit={createTeamUser}>
            <label>Name<input value={teamForm.name} onChange={(e) => setTeamForm({ ...teamForm, name: e.target.value })} required /></label>
            <label>Email<input type="email" value={teamForm.email} onChange={(e) => setTeamForm({ ...teamForm, email: e.target.value })} required /></label>
            <label>Temporary password<input type="password" value={teamForm.password} onChange={(e) => setTeamForm({ ...teamForm, password: e.target.value })} minLength={10} required autoComplete="off" /></label>
            <p className="muted small">Passwords must be at least 10 characters, with at least one letter and one digit.</p>
            <label>Role
              <select value={teamForm.role} onChange={(e) => setTeamForm({ ...teamForm, role: e.target.value })}>
                <option value="admin">admin</option>
                <option value="qa_lead">qa_lead</option>
                <option value="qa">qa</option>
                <option value="viewer">viewer</option>
              </select>
            </label>
            <button type="submit" disabled={teamSaving}>{teamSaving ? "Creating..." : "Create user"}</button>
          </form>
          {teamError && <p className="error">{teamError}</p>}
          {teamMsg && <p className="ok">{teamMsg}</p>}
        </>
      )}

      {isAdmin && audit && (
        <>
          <h3>Audit trail</h3>
          <p className="muted">
            Admin and security events: API keys and integration tokens saved or cleared
            (never the values), user accounts created or changed, and login lockouts.
          </p>
          {audit.length === 0 ? (
            <p className="muted">No events recorded yet.</p>
          ) : (
            audit.map((e) => (
              <div className="row" key={e.id}>
                <span>
                  <strong>{e.action.replaceAll("_", " ")}</strong>
                  {e.target && <> · {e.target}</>}
                  {e.detail && <><br /><span className="muted small">{e.detail}</span></>}
                </span>
                <span className="muted small">
                  {e.actor || "system"} · {new Date(e.created_at).toLocaleString()}
                </span>
              </div>
            ))
          )}
        </>
      )}

      <h3>Engine status</h3>
      <div className="panel stack">
        <div className="row"><span>Engine mode</span><strong>{engine.provider === "llm" ? "LLM failover chain" : "Template (offline, deterministic)"}</strong></div>
        <div className="row"><span>Configured chain</span><strong>{engine.chain.length ? engine.chain.join(" → ") : "None"}</strong></div>
        <div className="row"><span>Last served by</span><strong>{engine.provider_used || "No generation yet"}</strong></div>
        <div className="row"><span>At least one key configured</span><strong>{engine.ai_enabled ? "Yes" : "No"}</strong></div>
      </div>
      <h3>Engine output so far</h3>
      <div className="stats">
        <div><strong>{s.cases_generated}</strong><span>cases generated</span></div>
        <div><strong>{s.cases_pending_review}</strong><span>pending review</span></div>
        <div><strong>{s.cases_accepted}</strong><span>accepted</span></div>
        <div><strong>{s.cases_rejected}</strong><span>rejected</span></div>
        <div><strong>{s.acceptance_rate === null ? "no reviews yet" : `${s.acceptance_rate}%`}</strong><span>acceptance rate</span></div>
        <div><strong>{s.ambiguities_open}</strong><span>ambiguities open</span></div>
        <div><strong>{s.leaks_total}</strong><span>leaks logged</span></div>
      </div>
      <button onClick={loadAll}>Refresh</button>
    </div>
  );
}
