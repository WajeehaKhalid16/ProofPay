# ProofPay

> Human-approved agreements. AI-powered payments. Enforced boundaries.

AI agents can create payment requests, but they cannot go beyond what both the freelancer and the client have actually approved.

**Status:** initial scaffold only. No application code has been written yet. ProofPay is being built phase by phase for the PayPal AI Hackathon ("Build What's Next with PayPal and AI", Devpost).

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

Taken from `CONTEXT.md` section 10. Not installed yet.

| Layer | Choice |
|---|---|
| Frontend | React (Vite) or Next.js (to be chosen) |
| Backend | Python + FastAPI, Pydantic |
| Database | SQLite |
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
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/       FastAPI route handlers
│   │   │   └── schemas/      Pydantic request/response models
│   │   ├── config/           settings loaded from environment variables
│   │   ├── db/
│   │   │   └── migrations/   schema migrations (SQLite)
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
│   ├── public/
│   └── src/
│       ├── api/              backend API client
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

## Setup

Not available yet. Setup and run instructions will be added as each phase lands.

Configuration lives in `.env` (copied from `.env.example`). PayPal credentials go in backend environment variables only and are never exposed to the browser or the payment agent.

## License

Not chosen yet. `CONTEXT.md` suggests an open-source license (for example MIT), and the hackathon requires one in the repo.

## Disclaimer

ProofPay is a hackathon prototype using PayPal Sandbox and fake data only. It does not hold funds, does not provide escrow, and does not create legally binding agreements. The agreement record is a tamper-evident hash chain, not an immutable ledger.
