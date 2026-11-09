# ProofPay

> Human-approved agreements. AI-powered payments. Enforced boundaries.

AI agents can create payment requests, but they cannot go beyond what both the freelancer and the client have actually approved.

**Status:** Phase 1 (application foundation). The FastAPI backend, SQLite initialization and React + Vite shell run locally, connected through a health check. The agreement workflow, gateway, payment agent, PayPal integration and memory features are not built yet. ProofPay is being built phase by phase for the PayPal AI Hackathon ("Build What's Next with PayPal and AI", Devpost).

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

## Tech stack

Taken from `CONTEXT.md` section 10.

| Layer | Choice |
|---|---|
| Frontend | React 19 + Vite 6 (plain JavaScript) |
| Backend | Python 3.13, FastAPI, Pydantic, pydantic-settings, Uvicorn |
| Database | SQLite (Python standard library `sqlite3`) |
| AI | Local model via Ollama, or a free hosted tier (to be chosen) |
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
│   │   ├── api/
│   │   │   ├── routes/       FastAPI route handlers (health.py)
│   │   │   └── schemas/      Pydantic request/response models
│   │   ├── config/           settings loaded from environment variables
│   │   ├── db/               connections, transactions, init_db()
│   │   │   └── migrations/   numbered .sql files applied in order at startup
│   │   ├── conversations/    shared workspace and persistent conversation history
│   │   ├── agreements/
│   │   │   ├── extraction/   AI agreement extractor (terms as JSON)
│   │   │   ├── validation/   schema and arithmetic checks in code
│   │   │   └── versions/     approvals and hash-chained version store
│   │   ├── agents/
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
│       ├── api/              backend API client (client.js, health.js)
│       ├── hooks/            React hooks (useBackendHealth)
│       ├── components/
│       └── pages/            workspace, approval, agent console, verification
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

### 4. Tests

```powershell
cd backend
.venv\Scripts\python -m pytest
```

Tests use a temporary database and never read your `.env`.

## License

Not chosen yet. `CONTEXT.md` suggests an open-source license (for example MIT), and the hackathon requires one in the repo.

## Disclaimer

ProofPay is a hackathon prototype using PayPal Sandbox and fake data only. It does not hold funds, does not provide escrow, and does not create legally binding agreements. The agreement record is a tamper-evident hash chain, not an immutable ledger.
