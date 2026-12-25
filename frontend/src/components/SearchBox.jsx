import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";

/** Global search for the top bar (Build 6): searches the current project's
 * stories and test cases via GET /api/projects/{id}/search. Input is
 * debounced; an empty query shows nothing. Clicking a story result opens
 * the story; clicking a case result opens the case's story. */
export default function SearchBox({ project, onOpenStory }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);

  useEffect(() => {
    const q = query.trim();
    if (!project || !q) {
      setResults(null);
      setBusy(false);
      return undefined;
    }
    setBusy(true);
    const mine = ++seq.current;
    const timer = setTimeout(() => {
      api(`/api/projects/${project.id}/search?q=${encodeURIComponent(q)}`)
        .then((r) => {
          if (seq.current !== mine) return; // a newer query superseded this one
          setResults(r);
          setBusy(false);
        })
        .catch(() => {
          if (seq.current !== mine) return;
          setResults(null);
          setBusy(false);
        });
    }, 300);
    return () => clearTimeout(timer);
  }, [query, project?.id]);

  function pick(story) {
    if (!story) return;
    onOpenStory(story);
    setOpen(false);
    setQuery("");
    setResults(null);
  }

  const hasResults = results && (results.stories.length > 0 || results.cases.length > 0);
  const showPanel = open && !!query.trim();

  return (
    <div className="searchbox">
      <input
        type="search"
        aria-label="Search stories and test cases"
        placeholder="Search stories & cases..."
        value={query}
        onChange={(e) => { setQuery(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onKeyDown={(e) => { if (e.key === "Escape") { setOpen(false); } }}
      />
      {showPanel && (
        <div className="search-results" role="listbox">
          {busy && <p className="muted small search-note">Searching...</p>}
          {!busy && results && !hasResults && (
            <p className="muted small search-note">No matches in this project.</p>
          )}
          {!busy && hasResults && (
            <>
              {results.stories.length > 0 && (
                <>
                  <p className="search-group">Stories</p>
                  {results.stories.map((s) => (
                    <button type="button" key={`s-${s.id}`} className="search-item"
                            onClick={() => pick(s)}>
                      <span className="badge">{s.ref}</span> {s.title}
                    </button>
                  ))}
                </>
              )}
              {results.cases.length > 0 && (
                <>
                  <p className="search-group">Test cases</p>
                  {results.cases.map((c) => (
                    <button type="button" key={`c-${c.id}`} className="search-item"
                            onClick={() => pick(c.story)}>
                      <span className="badge">{c.ref}</span> {c.title}
                      <span className="muted small"> · {c.story_ref}</span>
                    </button>
                  ))}
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
