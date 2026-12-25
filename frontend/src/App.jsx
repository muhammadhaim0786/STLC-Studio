import { useEffect, useState } from "react";
import { api, getToken, setToken } from "./api/client";
import BoardPage from "./pages/BoardPage";
import DashboardPage from "./pages/DashboardPage";
import SprintsPage from "./pages/SprintsPage";
import StoryPage from "./pages/StoryPage";
import ReviewPage from "./pages/ReviewPage";
import InboxPage from "./pages/InboxPage";
import ExecutionPage from "./pages/ExecutionPage";
import TraceabilityPage from "./pages/TraceabilityPage";
import LeaksPage from "./pages/LeaksPage";
import GatePage from "./pages/GatePage";
import SettingsPage from "./pages/SettingsPage";
import SearchBox from "./components/SearchBox";

const TABS = [
  { id: "dashboard", label: "Dashboard" },
  { id: "board", label: "Board" },
  { id: "sprints", label: "Sprints" },
  { id: "review", label: "Review" },
  { id: "inbox", label: "Inbox" },
  { id: "execution", label: "Execution" },
  { id: "traceability", label: "Traceability" },
  { id: "leaks", label: "Leaks" },
  { id: "gate", label: "Release Gate" },
];

const THEMES = [
  { id: "default", label: "Default" },
  { id: "light", label: "Light" },
  { id: "dark", label: "Dark" },
  { id: "system", label: "System" },
];

function resolveTheme(mode) {
  if (mode === "system") {
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  return mode;
}

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem("stlc-theme") || "default");

  useEffect(() => {
    localStorage.setItem("stlc-theme", theme);
    document.documentElement.dataset.theme = resolveTheme(theme);
    if (theme !== "system") return undefined;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => { document.documentElement.dataset.theme = resolveTheme("system"); };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [theme]);

  const themePicker = (
    <select aria-label="Theme" value={theme} onChange={(e) => setTheme(e.target.value)} style={{ width: "auto" }}>
      {THEMES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
    </select>
  );
  const [user, setUser] = useState(null);
  const [projects, setProjects] = useState([]);
  const [project, setProject] = useState(null);
  const [tab, setTab] = useState("dashboard");
  const [story, setStory] = useState(null);
  const [loginForm, setLoginForm] = useState({ email: "demo@stlc.local", password: "demo1234" });
  const [newProject, setNewProject] = useState({ key: "", name: "" });
  const [error, setError] = useState("");
  const [bannerDismissed, setBannerDismissed] = useState(
    () => sessionStorage.getItem("stlc-ai-banner-dismissed") === "1"
  );

  function refreshUser() {
    api("/api/auth/me").then(setUser).catch(() => {});
  }

  useEffect(() => {
    const onConfig = () => refreshUser();
    window.addEventListener("stlc-ai-config", onConfig);
    return () => window.removeEventListener("stlc-ai-config", onConfig);
  }, []);

  function dismissBanner() {
    sessionStorage.setItem("stlc-ai-banner-dismissed", "1");
    setBannerDismissed(true);
  }

  async function loadProjects() {
    const list = await api("/api/projects");
    setProjects(list);
    if (list.length && !project) setProject(list[0]);
  }

  useEffect(() => {
    if (getToken()) {
      api("/api/auth/me").then((u) => { setUser(u); loadProjects(); }).catch(() => setToken(null));
    }
  }, []);

  async function login(e) {
    e.preventDefault();
    setError("");
    try {
      const r = await api("/api/auth/login", { method: "POST", body: JSON.stringify(loginForm) });
      setToken(r.access_token);
      setUser(r.user);
      const list = await api("/api/projects");
      setProjects(list);
      if (list.length) setProject(list[0]);
    } catch (err) { setError(err.message); }
  }

  async function createProject(e) {
    e.preventDefault();
    try {
      const p = await api("/api/projects", { method: "POST", body: JSON.stringify(newProject) });
      setNewProject({ key: "", name: "" });
      setProjects((prev) => [...prev, p]);
      setProject(p);
    } catch (err) { setError(err.message); }
  }

  async function importProjectFile(e) {
    const file = e.target.files && e.target.files[0];
    e.target.value = ""; // allow picking the same file again later
    if (!file) return;
    setError("");
    try {
      const text = await file.text();
      let payload;
      try {
        payload = JSON.parse(text);
      } catch {
        throw new Error("That file is not valid JSON.");
      }
      const r = await api("/api/projects/import", {
        method: "POST", body: JSON.stringify(payload),
      });
      setProjects((prev) => [...prev, r.project]);
      setProject(r.project);
      setStory(null);
      setTab("dashboard");
    } catch (err) {
      setError(`Import failed: ${err.message}`);
    }
  }

  function logout() {
    setToken(null);
    setUser(null); setProject(null); setProjects([]);
  }

  if (!user) {
    return (
      <main className="login-wrap">
        <form className="login-card" onSubmit={login}>
          <h1>STLC Studio</h1>
          <p className="muted">Plan the sprint in the same tool, and the moment the sprint starts, your test cases are already written.</p>
          {error && <p className="error">{error}</p>}
          <label>Email<input type="email" value={loginForm.email} onChange={(e) => setLoginForm({ ...loginForm, email: e.target.value })} required /></label>
          <label>Password<input type="password" value={loginForm.password} onChange={(e) => setLoginForm({ ...loginForm, password: e.target.value })} required /></label>
          <button type="submit">Sign in</button>
          <p className="muted small">Demo login is prefilled (fictional demo account, local only).</p>
          <label>Theme{themePicker}</label>
        </form>
      </main>
    );
  }

  return (
    <div className="shell">
      <header className="topbar">
        <strong>STLC Studio</strong>
        <select value={project?.id || ""} onChange={(e) => { setProject(projects.find((p) => p.id === Number(e.target.value))); setStory(null); setTab("dashboard"); }}>
          {projects.map((p) => <option key={p.id} value={p.id}>{p.key} · {p.name}</option>)}
        </select>
        {project && <SearchBox project={project} onOpenStory={(s) => { setStory(s); }} />}
        <span className="spacer" />
        {themePicker}
        <span className="muted">{user.name} ({user.role})</span>
        <button className="link" onClick={logout}>Sign out</button>
      </header>
      {user.ai_enabled === false && !bannerDismissed && (
        <div className="banner" role="status">
          <span>AI engine is off. Add at least one API key in Settings to switch it on. The template provider keeps working meanwhile.</span>
          <span className="spacer" />
          {(user.role === "admin" || user.role === "qa_lead") && (
            <button onClick={() => { setTab("settings"); setStory(null); }}>Open Settings</button>
          )}
          <button className="link" onClick={dismissBanner}>Dismiss</button>
        </div>
      )}
      <form className="inline-form pad" onSubmit={createProject}>
        <input value={newProject.key} onChange={(e) => setNewProject({ ...newProject, key: e.target.value.toUpperCase() })} placeholder="KEY (e.g. SHOP)" maxLength={10} />
        <input value={newProject.name} onChange={(e) => setNewProject({ ...newProject, name: e.target.value })} placeholder="New project name" />
        <button type="submit">Create project</button>
        <label className="import-pick">
          Import project
          <input type="file" accept="application/json,.json" hidden onChange={importProjectFile} />
        </label>
      </form>
      {error && <p className="error pad">{error}</p>}
      <nav className="tabs">
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id && !story ? "tab active" : "tab"} onClick={() => { setTab(t.id); setStory(null); }}>{t.label}</button>
        ))}
        {(user.role === "admin" || user.role === "qa_lead") && (
          <button className={tab === "settings" && !story ? "tab active" : "tab"} onClick={() => { setTab("settings"); setStory(null); }}>Settings</button>
        )}
      </nav>
      <main className="content">
        {!project && tab !== "settings" && <p className="muted">Create a project to begin.</p>}
        {!story && tab === "settings" && <SettingsPage user={user} />}
        {project && story && <StoryPage story={story} user={user} onBack={() => setStory(null)} />}
        {project && !story && tab === "dashboard" && <DashboardPage project={project} />}
        {project && !story && tab === "board" && <BoardPage project={project} onOpenStory={setStory} />}
        {project && !story && tab === "sprints" && <SprintsPage project={project} />}
        {project && !story && tab === "review" && <ReviewPage project={project} />}
        {project && !story && tab === "inbox" && <InboxPage project={project} />}
        {project && !story && tab === "execution" && <ExecutionPage project={project} />}
        {project && !story && tab === "traceability" && <TraceabilityPage project={project} />}
        {project && !story && tab === "leaks" && <LeaksPage project={project} />}
        {project && !story && tab === "gate" && <GatePage project={project} />}
      </main>
    </div>
  );
}
