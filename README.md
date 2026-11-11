# ProofPay

> Human-approved agreements. AI-powered payments. Enforced boundaries.

AI agents can create payment requests, but they cannot go beyond what both the freelancer and the client have actually approved.

**Status:** Phase 2 (agreement and workspace). Built so far: the application foundation (Phase 1) plus a shared project workspace, a persistent conversation, editable agreement drafts with milestones, and AI-assisted proposal of terms. Not built yet: bilateral approval, frozen hash-chained versions, the Authorization Gateway, the payment agent, PayPal integration and the memory features. ProofPay is being built phase by phase for the PayPal AI Hackathon ("Build What's Next with PayPal and AI", Devpost).

Read [`CONTEXT.md`](CONTEXT.md) first. It is the single source of truth for requirements, architecture, scope, and rules.

## How it works (planned)

1. A freelancer and a client discuss the work in a shared workspace.
2. An AI extracts structured terms (scope, milestones, amounts, currency) for human review.
3. Both parties approve. The terms are frozen as a hash-chained agreement version.
4. A payment agent can request invoices only through a restricted `request_invoice` tool.
5. A deterministic Authorization Gateway checks every request against the latest frozen version.
6. Allowed requests create a PayPal Sandbox invoice. Blocked requests are logged with reason codes.
7. A verification page shows the version chain, approvals, invoices, and every decision.

## Core security principles

1. The LLM cannot authorize payments.
2. The Authorization Gateway is the sole authority for ALLOW/BLOCK decisions.
3. The Payment Agent cannot directly access PayPal credentials or APIs.
4. Memory is contextual information, not authorization.
5. Conversation messages cannot replace bilateral human approval.
6. Only approved and frozen agreement versions establish payment authority.
7. PayPal Sandbox is called only after a successful gateway decision.
8. Financial calculations must use deterministic code and `Decimal` arithmetic.

## Scope

**Original scope** (`CONTEXT.md` section 14): two demo users and a shared conversation; AI term extraction with human review and approval; hash-chained versions and approvals; the Authorization Gateway; PayPal Sandbox invoice creation; a payment agent that calls `request_invoice`; a verification page with decision log; a prompt-injection test.

**Added 9 Nov 2026** (`CONTEXT.md` section 0): persistent conversation history; long-term memory; semantic memory retrieval; evidence-grounded AI responses; source references and provenance; abstention when reliable evidence is insufficient; hallucination-resistant AI behavior. These features are approved but not yet designed. They inform and explain; they never take part in authorization.

## Phase 2: agreement and workspace

**Prototype assumptions.** This is a local demo with no authentication. A workspace stores the freelancer's and client's display names; they are not verified identities. In the conversation, whoever is at the keyboard chooses who is speaking. This is a demo convenience, not proof of who said what.

What works:

- **Workspaces.** Create projects with a title, description, freelancer name and client name. Projects are listed on the home page.
- **Persistent conversation.** Messages are stored in SQLite with an id, project id, role, content and timestamp, and returned in order. Empty messages are rejected. People post as `freelancer` or `client`. Only the backend itself writes `assistant` messages, so AI messages cannot be forged through the API.
- **Agreement draft.** One editable draft per project, holding the title, scope, deliverables, currency, total, milestones, revision allowance and additional terms. Its status is always `draft`, and the database only allows that value. Saving replaces the whole draft. Individual milestone endpoints support add, edit, reorder and remove.
- **Concurrency (revisions).** Every draft has a `revision` number. Every write after creation must send the revision it was based on in an `If-Match: "<revision>"` header.
  - A missing header gets 428 `REVISION_REQUIRED`.
  - An out-of-date revision gets 409 `REVISION_CONFLICT`, and nothing is changed.
  - A successful write increases the revision by exactly one. A failed write changes nothing, including the revision.
  - The revision check, all validation and the write happen in one locked transaction.
  - The UI shows a conflict message and never retries automatically. Your edits stay in the editor until you choose "Load latest version".
- **Money rules.** Every amount is a `Decimal`, stored as a canonical ASCII string and sent through the API as a JSON string. JSON numbers are rejected, so no amount ever passes through a float. Database triggers also reject malformed money text.
  - **Rejected on save (422):**
    - amounts that are not positive, have too many decimal places for the currency, use non-ASCII digits, or aren't numbers at all
    - unsupported currencies, and milestone currencies that differ from the draft's
    - a revision allowance that isn't a whole number (`true`, `"2"` and `2.5` are all rejected)
    - names made only of invisible characters
  - **Changing the currency** re-checks every milestone amount against it.
  - **No silent rounding:** displayed amounts are never rounded. Excess precision would be shown as is and reported as `AMOUNT_PRECISION_INVALID`.
  - **Reported but still saved** (it is a draft): a missing title, scope, deliverables, currency, total or milestones; a milestone with no amount; a milestone larger than the total; milestones that don't add up to the total. These are reported as `validation.issues`, and `validation.is_complete` is true only when there are none.
  - **Using the milestone sum as the total.** The draft's `milestone_sum` is only a suggestion. "Use milestone sum as total…" shows the current and suggested totals and warns that this changes the proposed price. The backend requires `{"confirm": true}`. Until then the original total is kept and the mismatch stays reported.
- **AI term proposal.** The backend sends only the conversation text to the configured model. It asks for JSON matching a fixed schema, parses numbers as `Decimal` and validates everything with Pydantic. Invalid output is an error (502), never a partial success. Then simple, deterministic checks run on the people's messages; message ids are never used as evidence:
  - **What counts as money.** An amount is kept only if it is written *as money*: next to a currency (`$500`, `500 USD`, `500 euros`) or after a money word such as total, price, budget, for, each or milestone.
  - **What doesn't count.** Page counts, quantities, percentages, dates, times and years don't count as money. Neither does shorthand such as `500k`, which is never matched and is flagged instead.
  - **Kept amounts are only matched, not verified.** The response lists the messages where each kept amount appears. It does not verify which milestone or total an amount belongs to.
  - **Competing prices.** Several different price-like amounts are flagged (`COMPETING_PRICES`). An amount written after the proposed total is flagged as possibly replacing it (`POSSIBLY_SUPERSEDED_PRICE`).
  - **Revision counts.** A revision allowance is kept only if that count is written in the conversation. Conflicting counts are flagged.
  - **Currency.** A currency is kept only if an amount is written with it. One inferred only from `$` or "dollars" is flagged as an assumption.
  - **Text fields are not checked.** Title, scope, deliverables, milestone names and descriptions, and additional terms are labelled as AI-written and unchecked. Questions written by the model are shown separately from ProofPay's own checks.

  The proposal is stored server-side (`ai_proposals`) but **never saved into the draft** automatically. A person reviews it, loads it into the editor, changes anything, and saves. If the editor has unsaved edits, loading a proposal asks first. The AI cannot save, approve or freeze a draft, or authorize anything. These checks reduce some fabrication risks; they do not prevent hallucination.
- **Provenance.** The server records where each saved value came from: `manual`, `ai_proposed` or `ai_reviewed`.
  - **How it decides.** The browser never sends provenance labels. When saving, it may only name the stored proposal it loaded (`source_proposal_id`). The server marks a value `ai_proposed` only if it equals that stored proposal's value. Unchanged values keep their provenance, and any edited value becomes `manual`.
  - **Reviewing AI values.** "Mark AI-proposed values as reviewed" turns `ai_proposed` into `ai_reviewed`. This is not approval.
  - **Display.** Provenance survives reloads and restarts, and the editor shows it as "AI-proposed" or "AI · reviewed" tags.
  - **`origin`** is derived by the server and can't be set by the client.
- **Manual drafting** works whether or not AI is configured.

### API endpoints

All responses are JSON. Errors use `{"error": {"code", "message", "fields": [{"field", "message"}]}}` and never include stack traces. Requests whose `Host` header is not a local host (`ALLOWED_HOSTS`) get 400 `INVALID_HOST`, which guards against DNS rebinding.

Draft writes marked **(If-Match)** require `If-Match: "<revision>"`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/ai/status` | Whether AI extraction is configured (no URLs or secrets) |
| POST | `/api/projects` | Create a workspace (201) |
| GET | `/api/projects` | List workspaces |
| GET | `/api/projects/{id}` | Get one workspace |
| GET | `/api/projects/{id}/messages` | Conversation, oldest first |
| POST | `/api/projects/{id}/messages` | Add a message as `freelancer` or `client` (201) |
| GET | `/api/projects/{id}/draft` | Current draft with validation (404 `DRAFT_NOT_FOUND` if none) |
| POST | `/api/projects/{id}/draft` | Create the draft, empty or with content (201, 409 if it exists) |
| PUT | `/api/projects/{id}/draft` | Replace the draft content, milestones included **(If-Match)** |
| POST | `/api/projects/{id}/draft/apply-milestone-sum` | Set total = exact milestone sum; body must be `{"confirm": true}` **(If-Match)** |
| POST | `/api/projects/{id}/draft/review-ai-fields` | Mark AI-proposed values as reviewed (not approval) **(If-Match)** |
| POST | `/api/projects/{id}/draft/milestones` | Add a milestone, optionally at a position (201) **(If-Match)** |
| PATCH | `/api/projects/{id}/draft/milestones/{mid}` | Edit a milestone (partial) **(If-Match)** |
| DELETE | `/api/projects/{id}/draft/milestones/{mid}` | Remove a milestone **(If-Match)** |
| PUT | `/api/projects/{id}/draft/milestones/order` | Reorder milestones **(If-Match)** |
| POST | `/api/projects/{id}/extraction` | Ask the AI to propose terms; stores and returns a proposal, never changes the draft |

Draft errors: `REVISION_REQUIRED` (428), `REVISION_CONFLICT` (409), `CANNOT_APPLY_SUM` (422), `NOTHING_TO_REVIEW` (422).
Extraction errors: `AI_NOT_CONFIGURED` (503), `AI_UNAVAILABLE` (503), `AI_INVALID_OUTPUT` (502), `NO_CONVERSATION` (422).

### Database migrations

Migrations live in `backend/app/db/migrations/` and are applied in filename order at startup. Each one runs once, in its own transaction, and is recorded in `schema_migrations`.

`0001_workspace_and_drafts.sql` creates the following tables. All have foreign keys and `CHECK` constraints, and money is stored as decimal `TEXT`, never `REAL`.

- `projects`
- `messages`, using `INTEGER AUTOINCREMENT` ids so the order is strict
- `agreement_drafts`, one per project, with status constrained to `'draft'`
- `agreement_milestones`, which take their currency from the draft

`0002_revisions_provenance.sql` adds to 0001 without editing it:

- a `revision` column on `agreement_drafts` (default 1; existing drafts start at 1)
- `ai_proposals`, which stores checked AI proposals per project
- `draft_field_provenance`, which records manual, AI-proposed or AI-reviewed per value, linked to its proposal
- triggers that reject malformed money text in milestone amounts and draft totals

There are no approval, version, invoice or decision tables yet. `ai_proposals` stores proposals only; they carry no authority.

### AI provider configuration

Set these in `.env`:

- `LLM_PROVIDER=ollama` (or `none` to turn AI off)
- `OLLAMA_BASE_URL=http://localhost:11434`
- `LLM_MODEL=<model name>`. Extraction stays off until this is set.
- `LLM_TIMEOUT_SECONDS=120`

To use Ollama, install it from ollama.com, then pull a 3B-8B model (`CONTEXT.md` section 10), for example `ollama pull llama3.2:3b`, and set `LLM_MODEL=llama3.2:3b`. Restart the backend after changing `.env`. If AI is not configured or unreachable, the workspace says so and manual drafting still works.

### Current limitations

- No authentication. The speaker chosen in the conversation is not verified.
- No approval, frozen versions or payment authority. A draft, even a complete one, authorizes nothing.
- The hosted free-tier AI provider is not implemented. Only Ollama is.
- The AI checks are simple rules, not language understanding:
  - They remove amounts written in words ("five hundred"), shorthand ("500k") and European formats ("1.250,00"); a person must enter these.
  - They can't tell which milestone an amount belongs to, or whether a price was later withdrawn. They only flag possible conflicts.
  - Text terms (scope, deliverables, legal terms) are not checked at all.
- Provenance can't detect AI text that a person retyped, or a client that saves AI values without naming the proposal. Those values are recorded as `manual`. "Manual" does not identify who made the change.
- A loaded proposal is kept only in the editor until saved. Reloading the page discards it; the stored proposal and the assistant note remain.
- Live extraction was tested with a mocked model, not with a real Ollama model.
- The transcript sent to the model is not size-limited, and there is no limit on concurrent extractions.

## Tech stack

Taken from `CONTEXT.md` section 10.

| Layer | Choice |
|---|---|
| Frontend | React 19 + Vite 6 (plain JavaScript) |
| Backend | Python 3.13, FastAPI, Pydantic, pydantic-settings, Uvicorn |
| Database | SQLite (Python standard library `sqlite3`) |
| AI | Local model via Ollama (implemented); a free hosted tier is allowed but not implemented |
| Payments | PayPal Sandbox, Invoicing API v2 |
| Hashing | Python `hashlib` SHA-256 |
| Testing | pytest |

## Project structure

```
ProofPay/
├── README.md                 this file
├── CONTEXT.md                source of truth: requirements, architecture, rules
├── .env.example              configuration placeholders (copy to .env, never commit .env)
├── .gitignore
├── data/                     local SQLite database (created at startup, git-ignored)
├── backend/
│   ├── requirements.txt      runtime dependencies (pinned)
│   ├── requirements-dev.txt  runtime + test dependencies
│   ├── pytest.ini
│   ├── app/
│   │   ├── main.py           FastAPI app factory and entry point
│   │   ├── errors.py         uniform JSON errors, no stack traces
│   │   ├── api/
│   │   │   ├── deps.py       request-scoped DB connection, AI provider factory
│   │   │   ├── routes/       thin route handlers (health, projects, messages, drafts, extraction)
│   │   │   └── schemas/      Pydantic request/response models
│   │   ├── config/           settings loaded from environment variables
│   │   ├── db/               connections, transactions, init_db(), helpers
│   │   │   └── migrations/   numbered .sql files applied in order at startup
│   │   ├── conversations/    projects (workspaces) and persistent messages
│   │   ├── agreements/
│   │   │   ├── drafts.py     editable drafts and milestones
│   │   │   ├── extraction/   AI proposal pipeline: schema, checks, service
│   │   │   ├── validation/   Decimal money rules and completeness checks
│   │   │   └── versions/     approvals and hash-chained version store (later phase)
│   │   ├── agents/
│   │   │   ├── providers.py  LLM provider abstraction (Ollama, none)
│   │   │   └── prompts/      prompt templates for the AI components
│   │   ├── memory/           long-term memory (added scope)
│   │   ├── retrieval/        evidence retrieval, grounding, provenance (added scope)
│   │   ├── gateway/          Authorization Gateway: deterministic rules and decision log
│   │   └── paypal/           PayPal Sandbox client, used only by the gateway
│   └── tests/
│       ├── unit/
│       ├── gateway/          one test per rule, including blocked cases
│       ├── security/         prompt-injection and boundary tests
│       ├── integration/
│       └── fixtures/         fake demo data only
├── frontend/
│   ├── package.json
│   ├── vite.config.js        dev server on :5173, proxies /api to the backend
│   ├── index.html
│   ├── public/
│   └── src/
│       ├── api/              backend API calls (client, health, projects, messages, drafts, extraction)
│       ├── hooks/            useBackendHealth, useAsync, useHashRoute
│       ├── lib/              display formatting and draft-editor state (no money arithmetic)
│       ├── components/       common/, projects/, workspace/ (conversation, draft editor, AI proposal)
│       └── pages/            HomePage (workspaces), WorkspacePage
├── docs/
│   ├── architecture/
│   └── phases/               per-phase notes
└── scripts/                  dev scripts, for example demo seeding
```

Two boundaries are enforced by this layout and must stay that way:

- Only `backend/app/gateway/` may call `backend/app/paypal/`.
- `backend/app/memory/` and `backend/app/retrieval/` must never be imported by `backend/app/gateway/`.

## Setup (Windows)

Requirements: Python 3.13 (with the `py` launcher) and Node.js 20 or newer. All commands are for PowerShell, run from the repository root unless stated.

### 1. Configuration

```powershell
Copy-Item .env.example .env
```

The defaults work for local development. `.env` is git-ignored; never commit it. Only variables starting with `VITE_` reach the browser, so never give a secret that prefix. PayPal credentials are read only by the backend, and not until the PayPal phase.

### 2. Backend (terminal 1)

```powershell
cd backend
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --reload
```

The API runs at http://127.0.0.1:8000. Check it at http://127.0.0.1:8000/api/health. Interactive API docs are at http://127.0.0.1:8000/docs. On first start the SQLite database is created at `data/proofpay.db`.

### 3. Frontend (terminal 2)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The "System status" card shows whether the backend answered the health check. If it says "Backend unavailable", start the backend and click "Check again".

Create a workspace, post a few messages as the freelancer and the client, then either start a blank draft or click "Propose terms from conversation" (needs AI configured, see above).

### 4. Tests

```powershell
cd backend
.venv\Scripts\python -m pytest
```

Tests use a temporary database, never read your `.env`, and use a mocked AI model, so no model, paid API or PayPal account is needed.

Frontend logic tests (Node's built-in test runner, no extra packages) and build check:

```powershell
cd frontend
npm test
npm run build
```

## License

Not chosen yet. `CONTEXT.md` suggests an open-source license (for example MIT), and the hackathon requires one in the repo.

## Disclaimer

ProofPay is a hackathon prototype using PayPal Sandbox and fake data only. It does not hold funds, does not provide escrow, and does not create legally binding agreements. The agreement record is a tamper-evident hash chain, not an immutable ledger.
