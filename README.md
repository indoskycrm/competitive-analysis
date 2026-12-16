# Competitive Analysis — proof of concept

A small FastAPI backend that researches a company and two competitors from **public web pages**, writes an evidence-backed comparison report, and emails it **from the customer's own connected mailbox** to a **different recipient**.

It is a two-day proof of concept for the assignment, not a production SaaS.

- Backend: FastAPI + SQLAlchemy 2 + SQLite by default (Postgres optional).
- Research: one reusable **n8n** workflow (graded path), or the same pipeline **inline** in the API process (tests and dry runs).
- Synthesis: any OpenAI-compatible chat API, plus a deterministic `mock` provider for tests.
- Email: SMTP or Gmail OAuth, one active mailbox per customer, secrets encrypted at rest.
- Isolation: every data query is scoped to the customer resolved from their API key.

New to the project? Start with `HANDOVER.md` for a one-page summary and the demo script. `IMPLEMENTATION.md` explains the architecture; `PLAN.md` is the internal working note.

## What is demonstrated

- Two sample customers, two different analyses, **one** backend and **one** workflow.
- Customer A cannot read Customer B's report or send from B's mailbox (`404` for another owner's id).
- A report with an executive summary, comparison table, profiles, similarities and differences, strengths and weaknesses, opportunities and threats, prioritised recommendations, source URLs, and a clear split between sourced facts and interpretation.
- Both a JSON report and a readable Markdown report.
- A real failure path: analysis completion and email delivery are **separate** statuses. A failed email is never reported as sent.
- An exported n8n workflow JSON with no secrets in it.

## Requirements

- Python 3.11 or newer (tested on 3.11).
- Optional: Docker Desktop for the n8n path.

## Quick start

From the `competitive-analysis` folder:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt

cp .env.example .env      # Windows: copy .env.example .env
```

Edit `.env` and set at least:

```dotenv
SECRET_KEY=<a long random string>
N8N_CALLBACK_SECRET=<a long random string>
```

`LLM_API_KEY` can stay empty for tests and the local demo. It must be set before a real report is generated.

### Run the tests

```bash
python -m pytest -q
```

Tests use in-memory SQLite, `EXECUTION_MODE=inline`, `LLM_PROVIDER=mock`, and patch the network collector, so they need no keys and no outbound calls.

### Run the in-process demo

```bash
python scripts/demo_local.py
```

It prints two customers, two analyses, the sender/recipient pairs, the cross-customer `404`s, and an excerpt of the Markdown report. No server, no keys, no email.

### Run the API

```bash
python -m uvicorn app.main:app --reload
```

- API docs: <http://localhost:8000/docs>
- Health: <http://localhost:8000/health>

The SQLite file is created at `data/app.db` on first start.

## API summary

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | none | Status, execution mode, whether an LLM key is configured |
| POST | `/customers` | none | Register; returns the API key **once** |
| GET | `/me` | Bearer | Current customer |
| POST | `/me/email/smtp` | Bearer | Connect or replace an SMTP mailbox |
| GET | `/me/email` | Bearer | Connected mailbox metadata (no secrets) |
| DELETE | `/me/email` | Bearer | Remove the mailbox |
| GET | `/me/email/gmail/start` | Bearer | Google consent URL |
| GET | `/oauth/gmail/callback` | signed state | Browser return path for Google |
| POST | `/analyses` | Bearer | Create and start an analysis |
| GET | `/analyses` | Bearer | List only the caller's analyses |
| GET | `/analyses/{id}` | Bearer | Read one analysis (owner only) |
| POST | `/analyses/{id}/deliver` | Bearer | Email the finished report |
| POST | `/webhooks/n8n/evidence` | `X-Callback-Secret` | n8n research callback |

Statuses:

- Analysis: `queued`, `running`, `completed`, `failed`.
- Email: `not_requested`, `pending`, `sent`, `failed`.

`POST /analyses` returns `201`. In `inline` mode the new row is `queued` and a background task moves it to `running`; in `n8n` mode it is committed as `running` before the webhook call (so a fast callback cannot be overwritten). Either way the run finishes as `completed` or `failed`.

## Sample walkthrough (two customers)

Start the API, then run these requests. Examples use `curl`; on PowerShell use `curl.exe` (plain `curl` is an alias for `Invoke-WebRequest`). In bash, keep the `$TOKEN` variables; in PowerShell assign them with `$TOKEN_A = "..."`.

### 1. Register two customers

```bash
curl -s -X POST http://localhost:8000/customers \
  -H "Content-Type: application/json" \
  -d '{"name":"Customer A"}'

curl -s -X POST http://localhost:8000/customers \
  -H "Content-Type: application/json" \
  -d '{"name":"Customer B"}'
```

Copy each `api_key` into `TOKEN_A` and `TOKEN_B`. The key is shown only here; the server stores a SHA-256 hash.

### 2. Connect each customer's own mailbox

SMTP example (a real account or an app password; `verify_connection` actually logs in when `true`):

```bash
curl -s -X POST http://localhost:8000/me/email/smtp \
  -H "Authorization: Bearer $TOKEN_A" \
  -H "Content-Type: application/json" \
  -d '{
    "sender_email": "customerA@gmail.com",
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "username": "customerA@gmail.com",
    "password": "APP_PASSWORD_HERE",
    "use_tls": true,
    "verify_connection": false
  }'
```

Repeat with `$TOKEN_B` and `customerB@gmail.com`. Use mailboxes you control; never email strangers.

Gmail OAuth instead:

```bash
curl -s http://localhost:8000/me/email/gmail/start -H "Authorization: Bearer $TOKEN_A"
```

Open the returned `authorization_url`, approve, and the callback stores the connection. Google must return a refresh token; if it does not, revoke the app's access and connect again.

### 3. Create the two analyses

```bash
curl -s -X POST http://localhost:8000/analyses \
  -H "Authorization: Bearer $TOKEN_A" \
  -H "Content-Type: application/json" \
  -d @examples/customer_a.json

curl -s -X POST http://localhost:8000/analyses \
  -H "Authorization: Bearer $TOKEN_B" \
  -H "Content-Type: application/json" \
  -d @examples/customer_b.json
```

Save the two `id` values as `ID_A` and `ID_B`.

### 4. Show isolation

```bash
# A reads its own report
curl -s http://localhost:8000/analyses/$ID_A -H "Authorization: Bearer $TOKEN_A"

# A tries to read B's report -> 404
curl -s -o /dev/null -w "%{http_code}\n" \
  http://localhost:8000/analyses/$ID_B -H "Authorization: Bearer $TOKEN_A"

# A tries to send from B's mailbox context -> 404
curl -s -o /dev/null -w "%{http_code}\n" \
  -X POST http://localhost:8000/analyses/$ID_B/deliver \
  -H "Authorization: Bearer $TOKEN_A"
```

### 5. Deliver the report

```bash
curl -s -X POST http://localhost:8000/analyses/$ID_A/deliver \
  -H "Authorization: Bearer $TOKEN_A"
```

`200` means `email_status=sent`. `502` means `email_status=failed` while `status` stays `completed`; the `email_error` field explains why.

The recipient must differ from the connected sender. A request whose recipient equals the sender fails and is never marked sent.

## The n8n path

The backend calls one reusable workflow and waits for its callback. n8n does the public fetches; the backend calls the LLM and sends email. **LLM keys and mailbox secrets never enter the workflow JSON or the webhook payload.**

### 1. Start n8n

```bash
docker compose up -d n8n
```

#for n8n + backend
```bash
docker compose up -d
```

Open <http://localhost:5678>, create the local owner account.

### 2. Import the workflow

Import `n8n/competitive-analysis-workflow.json`, then **activate** it. The production URL is:

```
http://localhost:5678/webhook/competitive-analysis
```

The test URL (`/webhook-test/...`) is not the one the backend calls.

The callback node reads the secret from `$env.N8N_CALLBACK_SECRET`. `docker-compose.yml` sets `N8N_BLOCK_ENV_ACCESS_IN_NODE=false` and passes the secret from your environment, so it must match `N8N_CALLBACK_SECRET` in `.env`.

### 3. Point the backend at n8n

Run the API on the host (not in Compose):

```dotenv
EXECUTION_MODE=n8n
N8N_WEBHOOK_URL=http://localhost:5678/webhook/competitive-analysis
N8N_CALLBACK_URL=http://host.docker.internal:8000/webhooks/n8n/evidence
```

Then restart the API. If both services run in Compose, override the callback URL to `http://backend:8000/webhooks/n8n/evidence`.

### 4. Submit an analysis

Repeat the sample requests above. The analysis stays `running` until n8n posts back. A missing callback older than `ANALYSIS_TIMEOUT_SECONDS` is marked `failed` on the next read.

## Failure demo

Two reliable ways to show that completion and delivery are separate:

1. **No mailbox:** deliver before connecting email. `POST /analyses/{id}/deliver` returns `502`, `email_status=failed`, `email_error="No active email connection for this customer."`, and `status` remains `completed`.
2. **Workflow down:** set `EXECUTION_MODE=n8n`, stop the n8n container, submit an analysis. The trigger fails, `status=failed`, `email_status=not_requested`, and no report is invented.

A synthesis failure also leaves `email_status=not_requested`; mail is sent only after a report exists.

## Configuration

Names only; sample values are in `.env.example`. Never commit `.env`.

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | API-key/OAuth-state signing and fallback encryption key |
| `EMAIL_ENCRYPTION_KEY` | Optional Fernet key; derived from `SECRET_KEY` when empty |
| `DATABASE_URL` | `sqlite:///./data/app.db` by default; `postgresql+psycopg://...` for Postgres |
| `EXECUTION_MODE` | `inline` or `n8n` |
| `N8N_WEBHOOK_URL` | Production webhook the backend posts to |
| `N8N_CALLBACK_URL` | URL n8n posts evidence back to |
| `N8N_CALLBACK_SECRET` | Shared secret checked on the callback |
| `ANALYSIS_TIMEOUT_SECONDS` | Stale `running` rows become `failed` |
| `LLM_PROVIDER` | `openai` (any compatible API) or `mock` |
| `LLM_BASE_URL` | Base URL; `/chat/completions` is appended |
| `LLM_API_KEY` | Empty by default; required for `openai` |
| `LLM_MODEL` | Model name |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Gmail OAuth client |
| `GOOGLE_REDIRECT_URI` | Must match the Google console entry |

Gemini-compatible example (still `LLM_PROVIDER=openai`):

```dotenv
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
LLM_MODEL=gemini-2.0-flash
```

## Design notes and limits

- **No invented facts.** The model must mark unknowns as unavailable. After synthesis, sourced claims whose URLs were not fetched in that run are dropped, and the real fetched URL list is written by the backend.
- **SSRF guard.** Localhost, `.local`, `.internal`, and literal private, loopback, link-local, reserved, and multicast addresses are rejected; DNS answers are re-checked at fetch time. This is a local demo, not a hardened crawler.
- **Politeness.** Outbound fetches send a clear User-Agent and honor `robots.txt` for extra pages. `401`/`403` pages are recorded as unavailable. No logins, cookies, or paywall bypasses.
- **Secrets.** API keys are stored as SHA-256. Mailbox secrets are Fernet-encrypted and never returned by the API, written to logs, or placed in the workflow JSON.
- **SQLite vs Postgres.** SQLite keeps the proof zero-install; Postgres is supported through `DATABASE_URL`. This is a deliberate scope choice for a two-day proof.
- **Out of scope:** production deployment, frontend, billing, continuous monitoring, and bypassing access controls.

## Repository layout

```
competitive-analysis/
  PLAN.md
  README.md
  IMPLEMENTATION.md
  HANDOVER.md
  requirements.txt
  .env.example
  Dockerfile
  docker-compose.yml
  n8n/competitive-analysis-workflow.json
  examples/customer_a.json
  examples/customer_b.json
  app/
    main.py, config.py, database.py, models.py, schemas.py,
    security.py, deps.py, serialize.py
    routers/  customers, email_accounts, oauth, analyses, webhooks
    services/ research, llm, report, emailer, pipeline, n8n_client
  scripts/demo_local.py
  tests/conftest.py, tests/test_api.py
```
