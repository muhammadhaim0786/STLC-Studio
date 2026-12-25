# Changelog

All notable changes to STLC Studio, by build. Versions follow the build
numbers: Build N ships as 0.N.0.

## 0.6.0 — Build 6: security hardening, backup/restore, search, packaging

- **Login rate limiting**: 5 failed attempts for one email inside 15
  minutes lock further attempts (HTTP 429) until the window passes; a
  successful login resets the counter. Counters are in-memory, the right
  size for this local single-process product.
- **Password policy**: every password set (registration, admin user
  creation) must be at least 10 characters with a letter and a digit;
  violations return 400 with a plain message.
- **Audit trail**: a new audit table records API keys and integration
  tokens saved/cleared (never the values), user created / role changed /
  deactivated / reactivated, and login lockouts. Admins read it via
  `GET /api/audit` and the Settings → Audit trail section.
- **Project backup / restore**: `GET /api/projects/{id}/backup` downloads
  the whole project (sprints, stories, cases, runs + results,
  ambiguities, leaks, comments, activity) as versioned JSON with no
  secrets in it; `POST /api/projects/import` recreates it as a new
  project with remapped ids and regenerated refs. Dashboard gains a
  "Backup JSON" button; the project bar gains an "Import project" picker.
- **Global search**: a top-bar search box queries stories and test cases
  in the current project (`GET /api/projects/{id}/search`), grouped, and
  opens the matching story (or the case's story) on click.
- **Packaging**: `PILOT_GUIDE.md` for pilot teams; version 0.6.0.

## 0.5.0 — Build 5: dashboard, team management, story collaboration

- **Dashboard** landing tab: sprint, engine, quality (gate verdict +
  coverage) and leaks cards aggregated from live data by
  `GET /api/projects/{id}/dashboard`; empty metrics render as honest
  empty states.
- **Team management** (Settings, admin only): list users, create with a
  temporary password, change roles, deactivate/reactivate. Deactivated
  users cannot sign in; the last active admin is protected.
- **Story comments + activity trail**: comments with author/timestamp
  (author or admin deletes) and an automatically recorded trail (created,
  status changed, sprint moves, case generation, review decisions).

## 0.4.0 — Build 4: real integrations, chain tuning, case export

- **GitHub integration**: personal access token in Settings (Test calls
  `GET api.github.com/user`); per-project repository; open-issue import
  into the backlog with dedup by external id; live pull-request linking
  on the story page by story ref, degrading gracefully on outages.
- **Linear integration**: API key + optional team id in Settings; issue
  import with the same dedup rule.
- **Chain timeout tuning**: 30s per attempt; a timeout/connection failure
  skips the repair retry (kept only for malformed output).
- **Case export**: accepted cases as CSV from the Review queue and the
  story page.

## 0.3.0 — Build 3: Settings-managed AI keys with failover chain

- **Provider registry**: Gemini, Groq, OpenRouter, Mistral, SambaNova,
  Cohere, NVIDIA and OpenAI, each with its own key in the backend .env,
  saved from Settings and hot-reloaded (no restart).
- **Failover chain**: every generation walks the configured providers in
  order and falls back to the offline template provider only when the
  whole chain fails; the serving provider is reported. At least one key
  is required to switch the AI engine on; a first-run banner says so.
- Keys are never returned by any API; Settings shows only `configured`.

## 0.2.0 — Build 2: ambiguity inbox, leak analytics, richer engine

- **Ambiguity Inbox**: on sprint start the engine flags untestable
  criteria (no actor, vague words, no measurable outcome, contradictions)
  with a clarification question; humans answer or dismiss, board cards
  carry an AMBIGUOUS badge.
- **Leak log + analytics**: escaped defects with severity, escape phase
  and root cause; per-sprint leakage rate computed honestly (no data →
  "no data", never a fake 0%).
- **Template engine enrichment**: negative, boundary and permission
  cases per criterion where applicable; hardened LLM provider (strict
  JSON schema, one repair retry, template fallback); engine Settings
  screen with stats.

## 0.1.0 — Build 1: the sellable MVP

- Projects, drag-and-drop board, backlog, sprint lifecycle, stories with
  acceptance criteria.
- **STLC Engine**: starting a sprint generates draft test cases (exact
  steps, expected results, preconditions, test data) into a human review
  queue; the AI never approves its own output.
- Execution runs over accepted cases, traceability matrix, release gate
  report (READY / BLOCKED with named blockers).
- React + FastAPI + PostgreSQL via Docker Compose, local only; JWT auth
  with PBKDF2 password hashing, role checks, security headers; themes
  (default / light / dark / system), responsive web + mobile layouts.
