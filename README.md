# STLC Studio

**Version 0.6.0** (Build 6). See `CHANGELOG.md` for the build history and
`PILOT_GUIDE.md` for a pilot team's quick start and data rules.

All-in-one Jira-style workspace with an STLC Engine: plan the sprint in the
same tool, and the moment the sprint starts, your test cases are already
written. Built per the approved PRD v4.0 (Section 6 sellable MVP, Section 9
designs, Section 14 security architecture). Local only: no cloud deploy, no
external calls except an optionally configured AI provider.

## Run it (Docker, recommended)

```bash
cp .env.example .env
docker compose up --build
```

- Web app: http://localhost:8080
- API: http://localhost:8000 (docs at http://localhost:8000/docs, health at /health)
- Demo login (fictional demo account, seeded automatically):
  - Email: `demo@stlc.local`
  - Password: `demo1234`

Seed data is a fictional "Demo Shop" project only. No real company data is
used anywhere, per PRD Section 14.

## Run it without Docker (dev)

```bash
# backend (SQLite by default; set DATABASE_URL for PostgreSQL)
cd backend && python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000

# frontend (proxies /api to localhost:8000)
cd frontend && npm install && npm run dev   # http://localhost:5173
```

## What the MVP does (golden path)

1. Create a project, write stories with acceptance criteria (backlog or board).
2. Create a sprint, add stories, **Start sprint**: the STLC Engine generates
   clear, concise draft test cases for every story in the sprint (exact steps
   to reproduce, expected results, preconditions, test data).
3. Review queue: a human accepts, edits, or rejects each draft. AI never
   approves its own output.
4. Execution: create a run from accepted cases, mark pass/fail/blocked.
5. Traceability matrix: story -> cases -> latest result, with uncovered
   stories flagged.
6. Release gate report: READY or BLOCKED with named blockers (critical/high
   story with no accepted case, a failing accepted case) and warnings.

Board supports drag-and-drop status changes; every card shows its case state,
so a story with no cases is visible immediately, not discovered at the gate.

## Build 2 additions

- **Ambiguity Inbox**: on sprint start the engine also runs requirement
  analysis. Criteria that name no actor, use vague words ("fast", "properly",
  "etc"), state no measurable outcome, or contradict another criterion are
  flagged into the Inbox with the exact criterion text and a clarification
  question. A human answers with a clarification note or dismisses the flag;
  the engine never resolves its own flags. Board cards show an
  "AMBIGUOUS · n open" badge while open flags exist for the story.
- **Leak log + Leak Analytics** (Defects / Leaks tab): log an escaped defect
  with severity, optional story/sprint link, the phase where it should have
  been caught (requirements / design / dev / test) and a root-cause note.
  Analytics show honest counts only: totals, breakdowns by severity and by
  escape phase (CSS bars), and a per-sprint leakage-rate table (leaks
  attributed to the sprint vs defects caught in that sprint's test runs;
  a sprint with no defect data shows "no data", never a fake 0%).
- **Engine Settings** (admin / qa_lead only): active provider, whether an
  API key is configured (the key itself is never shown; env only), the model
  name from env, and engine stats (cases generated, pending, accepted,
  rejected, acceptance rate, open ambiguities, leaks logged).
- **Richer template engine**: per criterion it now writes, where the
  criterion's own words make them applicable, a positive case plus negative
  (invalid input / denied action), boundary (limits, expiry, amounts, with
  just-below / at / just-above values) and permission (roles, restrictions)
  cases, deduplicated by title. Story-level negative and permission cases
  remain as fallbacks when no criterion triggered them.
- **Hardened LLM provider**: one combined call per story returns cases and
  ambiguities in a strict JSON schema; the payload is validated field by
  field, retried once with a repair instruction on malformed output, and
  falls back to the template provider if still unusable, so a sprint start
  never fails because of the model.

Scripts: `backend/tests/test_golden_path.py` (pytest, 4 tests incl. Build 2
flows), `smoke_build2.py` (live HTTP smoke against a running server),
`shots.py` / `shots2.py` (Playwright screenshots into `shots/`).

## Build 4 additions

- **Chain timeout tuning**: each failover-chain attempt now times out after
  30s (was 60s), and a provider whose main attempt times out or fails to
  connect no longer gets a repair retry: re-sending the prompt cannot fix a
  dead provider. The repair retry is kept only for a provider that answered
  with malformed output. A dead provider therefore costs one 30s attempt
  instead of up to two 60s attempts before the chain moves on.
- **GitHub integration (real, token-based)**: Settings takes a personal
  access token (`GITHUB_TOKEN` in the backend .env, with a Test button that
  calls `GET api.github.com/user` and reports the account login). Each
  project stores its own repository (`owner/repo`, not a secret). "Import
  from GitHub" on the board/backlog pulls the repo's open issues in as
  backlog stories (labels map to priority); re-imports skip issues already
  imported (dedup by external id stored on the story). The story page lists
  linked pull requests live: any PR whose title or branch names the story
  ref, with its open / merged / closed state. A GitHub outage degrades to a
  "GitHub unreachable" note, never a broken page.
- **Linear integration (real, API-key based)**: Settings takes a Linear API
  key (`LINEAR_API_KEY`) and an optional team id (`LINEAR_TEAM_ID`), with a
  Test button (GraphQL viewer query). Import pulls the team's issues, or
  the key owner's assigned issues when no team is set, with the same
  dedup-by-external-id rule.
- **Case export**: the Review queue and the story page offer "Export CSV"
  for accepted cases (columns: ref, story ref, title, preconditions, steps,
  expected results, test data, priority, status), served by authenticated
  backend endpoints returning `text/csv`.

Integration credentials follow the same rules as AI keys: .env only,
hot-reloaded on save, and never returned by any API (Settings shows only
whether one is configured).

## Build 5 additions

- **Dashboard** (new default landing tab): `GET /api/projects/{id}/dashboard`
  aggregates four cards from live data: the active sprint (stories by
  status, progress), the STLC Engine (cases generated, pending review,
  acceptance rate, provider that served the latest generation), Quality
  (release gate verdict + blocker count, traceability coverage), and Leaks
  (total, leaks in the active sprint, top escape phase). Metrics without
  data are null and render as honest empty states.
- **Team management** (Settings, admin role only): `GET/POST /api/users`
  and `PATCH /api/users/{id}` list users, create them with a temporary
  password (same PBKDF2 hashing as registration), change roles, and
  deactivate/reactivate accounts. Deactivated users cannot sign in and
  their existing tokens stop working; the last active admin can never be
  deactivated or demoted. Password material is never returned.
- **Story collaboration**: stories gain comments (`GET/POST
  /api/stories/{id}/comments`, `DELETE /api/comments/{id}` for the author
  or an admin) and an activity trail (`GET /api/stories/{id}/activity`)
  recorded automatically where events happen: story created, status
  changed, moved to a sprint, cases generated on sprint start, and case
  review decisions (plus tracker imports). Both render on the story page.

## Build 6 additions

- **Login rate limiting**: after 5 failed login attempts for an email
  within 15 minutes, further attempts return HTTP 429 until the window
  passes; a successful login resets the counter. The counters are held
  in memory, which is the right size for this local single-process
  product (a multi-instance deployment would move them to a shared
  store).
- **Password policy**: every password set (self-registration and admin
  user creation) must be at least 10 characters with at least one letter
  and one digit; violations return 400 with a plain message. Existing
  accounts and the seeded demo login are not re-checked.
- **Audit trail**: a new `audit_events` table records admin/security
  events: an API key saved or cleared per provider, an integration token
  saved or cleared, a user created / role changed / deactivated /
  reactivated, and a login lockout. Secret values are never recorded.
  `GET /api/audit` (admin only) feeds the Settings → Audit trail section.
- **Project backup / restore**: `GET /api/projects/{id}/backup` returns
  the whole project (project, sprints, stories, cases, runs + results,
  ambiguities, leaks, comments, activity) as a versioned JSON download
  (`format` + `version` fields); people appear only as email addresses,
  never password hashes or secrets. `POST /api/projects/import` creates
  a NEW project from such a file: ids are remapped, story and case refs
  are regenerated consistently from the new project key, and imported
  cases keep their review status. The Dashboard has a "Backup JSON"
  button and the project bar an "Import project" file picker.
- **Global search**: a search box in the top bar queries
  `GET /api/projects/{id}/search?q=` across story titles/refs/
  descriptions and case titles/refs in the current project. Results are
  grouped (stories, then cases); clicking a story opens it, clicking a
  case opens its story. Input is debounced and an empty query shows
  nothing.
- **Packaging**: version 0.6.0, `CHANGELOG.md` (Builds 1-6), and
  `PILOT_GUIDE.md` (local run, Settings keys, GitHub/Linear connection,
  and the PRD Sec. 14 data rules: no real customer data, no credentials
  of other systems).

## STLC Engine providers

- `AI_PROVIDER=template` (default): deterministic offline generator. Per
  acceptance criterion: a positive case, plus negative, boundary and
  permission cases where the criterion's words make them applicable, and a
  deterministic ambiguity analysis of every criterion. The full flow works
  end to end with no key and no network.
- `AI_PROVIDER=openai` with `AI_API_KEY` set: calls an OpenAI-compatible chat
  endpoint with a strict JSON schema prompt (cases + ambiguities in one
  call), validates the payload, retries once on malformed output, and falls
  back to the template provider if the model output stays unusable. Keys
  come from the environment only, never from code, and are never shown in
  the UI (Settings shows only whether a key is configured).

## Integrations (Build 4: real GitHub + Linear)

GitHub and Linear live in `backend/app/integrations/` (`github.py`,
`linear.py`, status interface in `base.py`). Both are credential-based (no
OAuth): a GitHub personal access token and a Linear API key, managed from
Settings and stored only in the backend .env. Features: open-issue import
into the backlog with dedup by external id, and live GitHub pull-request
linking by story ref. Jira is out of scope (V1 migration import per PRD).

## Security (PRD Section 14, Build 1 subset)

- Passwords hashed with PBKDF2-HMAC-SHA256 (salted, 260k iterations).
- JWT bearer sessions, role checks on every write (viewer role is read-only).
- Secrets only via environment (`.env.example` documents them; `.env` is
  gitignored). No API key is hardcoded anywhere.
- Input validation with Pydantic schemas on every endpoint.
- Security headers on API and web responses (nosniff, DENY framing,
  referrer policy, CSP on the API).
- Local-only by design: the stack binds to localhost via Docker Compose.

## Layout

```
docker-compose.yml        PostgreSQL + backend + frontend (nginx)
backend/                  FastAPI + SQLAlchemy
  app/api/routes.py       REST API: auth, projects, sprints, stories, cases,
                          review, runs, traceability, gate, integrations
  app/engine/provider.py  STLC Engine (template + LLM providers)
  app/integrations/       real GitHub + Linear clients (Build 4)
  app/core/               config + password/JWT security
  app/models.py           Project -> Sprint -> Story -> Case -> Run chain
  app/seed.py             fictional demo data
  tests/                  golden-path test (pytest)
frontend/                 React + Vite, responsive (mobile/tablet/web),
                          standard CSS only, cross-browser
```

## Tests

```bash
cd backend && DATABASE_URL=sqlite:///./test.db pytest tests/ -q
```

The golden-path test covers: login, project, story, sprint start with engine
generation, review accept, run creation, execution pass, traceability link,
gate READY, sprint completion, integration stubs.
