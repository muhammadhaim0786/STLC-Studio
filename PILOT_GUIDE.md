# STLC Studio — Pilot Guide

A short guide for a pilot team running STLC Studio locally: how to start
it, connect the AI engine and the trackers, back up a project, and —
importantly — what must never be typed into it.

STLC Studio is a **local** product. It runs on one machine (or one team
server on your own network). There is no cloud copy of your data.

## 1. Run it

With Docker (recommended):

```bash
cp .env.example .env      # set POSTGRES_PASSWORD and JWT_SECRET
docker compose up --build
```

- Web app: http://localhost:8080
- API: http://localhost:8000 (health check at /health)

Without Docker, see the "Run it without Docker" section of the README.

First sign-in uses the seeded fictional demo account
(`demo@stlc.local` / `demo1234`, role qa_lead). An admin should create
real accounts for the team under **Settings → Team** and the team should
stop using the demo account. New passwords must be at least 10
characters with a letter and a digit.

## 2. Add AI keys in Settings (at least one required)

The STLC Engine writes draft test cases the moment a sprint starts. Out
of the box it uses the built-in **template provider**: fully offline and
deterministic. To switch the real AI engine on:

1. Sign in as an admin or qa_lead and open **Settings → AI Providers**.
2. Paste an API key for at least one provider (Gemini, Groq, OpenRouter,
   Mistral, SambaNova, Cohere, NVIDIA, OpenAI). Keys are written to the
   backend `.env` file on the machine running STLC Studio, take effect
   immediately, and are **never shown back** — Settings only displays
   whether a key is configured.
3. Use **Test** on a provider to prove a key works before relying on it.
4. Order the failover chain with the ↑/↓ buttons. On every generation
   the engine tries the configured providers in that order and moves to
   the next on any error, timeout or unusable output; the template
   provider is the final fallback, so a sprint start never fails because
   of a model.

While no key is configured, a banner at the top of the app says the AI
engine is off. Every key save/clear is written to the **audit trail**
(Settings → Audit trail, admins only) — the event, never the key.

## 3. Connect GitHub and Linear (optional)

Under **Settings → Integrations**:

- **GitHub**: paste a personal access token, press **Test** (it reports
  the account login), then set each project's repository (`owner/repo`)
  on the board. "Import from GitHub" pulls the repo's open issues into
  the backlog as stories; re-imports skip issues already imported. The
  story page shows live pull requests whose title or branch names the
  story ref.
- **Linear**: paste an API key (and optionally a team id), press
  **Test**, then use "Import from Linear" on the board/backlog.

Tokens live only in the backend `.env`, exactly like the AI keys.

## 4. Work a sprint

1. Create a project and write stories with acceptance criteria (one
   criterion per line; the clearer the criterion, the better the cases).
2. Create a sprint, move stories into it, **Start sprint** — the engine
   writes draft cases and flags unclear criteria into the **Inbox**.
3. Answer or dismiss the Inbox flags; review the cases (accept, edit,
   reject — a human always decides).
4. Run execution over accepted cases, watch the **Traceability** matrix
   and the **Release Gate**, and log escaped defects in the **Leak Log**
   so the next sprint learns from them.
5. Back up regularly: **Dashboard → Backup JSON** downloads the whole
   project. **Import project** (next to "Create project") restores such
   a file as a new project in any workspace.

## 5. Data rules — what must never be entered

STLC Studio's data classes (PRD Section 14) are simple:

- **Prohibited — never enter, not even "just to test":**
  - Real customer data of any kind: real names, emails, phone numbers,
    account numbers, health or payment details belonging to real people.
  - Credentials of other systems: production passwords, database
    connection strings, private keys, session cookies, or tokens for
    anything other than the AI providers and GitHub/Linear integrations
    described above (those have dedicated fields in Settings and are
    stored only in the server `.env`).
  - Source code, database dumps or documents from an employer's or a
    client's systems, unless your pilot agreement explicitly covers them
    and they have been sanitised first.
- **Pilot data — the intended use:** your own team's stories and
  acceptance criteria for the pilot product, written or sanitised so
  they contain no prohibited data; test cases; execution results; leak
  records describing defects in general terms.
- **Demo data:** the seeded "Demo Shop" project is fictional. Keep it
  or delete it; never mix real work into it.

Practical habits:

- Treat every story, comment and test-data field as if it will be read
  by the whole team and kept in backups — because it will.
- Backups are plain JSON: store them where you store other team
  documents, and never email a backup outside the team.
- The `.env` file on the server holds every secret the product knows.
  Keep its file permissions at 0600 (the app does this on save), never
  commit it, and rotate a key in Settings if one is ever exposed.
- Login attempts are rate-limited and lockouts are audited; if someone
  is locked out, an admin can see the event in the audit trail.

## 6. Who can do what

- **admin**: everything, including Team management and the audit trail.
- **qa_lead**: projects, engine and integration settings, all QA work.
- **qa**: day-to-day QA work (stories, cases, runs, comments).
- **viewer**: read-only.

The last active admin can never be deactivated or demoted, so the
workspace always keeps an administrator.
