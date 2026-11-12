# ProofPay

> Human-approved agreements. AI-powered payments. Enforced boundaries.

AI agents can create payment requests, but they cannot go beyond what both the freelancer and the client have actually approved.

**Status:** Phases 1 to 7 are built, and Phase 8 (regression, security hardening and documentation) is done. ProofPay has:
- shared workspaces with a persistent conversation
- editable, validated agreement drafts with AI-proposed terms
- demo identities with server-side sessions
- frozen, hash-chained agreement versions with bilateral approval
- long-term conversation memory and evidence-grounded assistant answers
- the deterministic Authorization Gateway, with a restricted Payment Agent
- PayPal Sandbox invoicing (Invoicing API v2) behind the gateway
- Braintree Sandbox payments (a PayPal service) behind the same gateway, confirmed by the client
- verification and audit views: chain verification, decision audit, a unified timeline, and JSON and CSV export

**Sandbox only:** ProofPay never uses live PayPal and never moves real money. An invoice is a payment request; money moves only if the client pays it in the PayPal Sandbox. ProofPay was built for the PayPal AI Hackathon ("Build What's Next with PayPal and AI", Devpost).

**Real PayPal Sandbox status:** the PayPal integration has been tested against a mocked PayPal API and a local fake PayPal server. It has **not yet been tested against the real PayPal Sandbox**, because no Sandbox credentials were available while building. The same is true of Braintree: it is tested with a fake client only. One-command checks and verification scripts are included for both; see [Real Sandbox verification results](#real-sandbox-verification-results).

Read [`CONTEXT.md`](CONTEXT.md) for requirements, architecture, scope and rules.

Contents: [How it works](#how-it-works) · [Architecture](#architecture) · [Setup on Windows](#setup-on-windows-fresh-clone) · [Configuration](#configuration-reference) · [Tests](#tests) · [Demo](#demo) · [API](#api) · [AI disclosure](#ai-disclosure) · [Security and limitations](#security-and-limitations) · [Design details](#design-details)

## How it works

1. A freelancer and a client discuss the work in a shared workspace.
2. An AI extracts structured terms (scope, milestones, amounts, currency) for human review.
3. Both parties approve. The terms are frozen as a hash-chained agreement version.
4. A payment agent can request invoices only through a restricted `request_invoice` tool.
5. A deterministic Authorization Gateway checks every request against the latest frozen version.
6. Allowed requests create a PayPal Sandbox invoice. Blocked requests are logged with reason codes.
7. An Audit tab verifies the hash chain on the backend and links every version, approval, decision and invoice, with a downloadable export.

## Architecture

```
Browser (React + Vite)       untrusted: roles, amounts, hashes and decisions it sends are ignored
   │  Authorization: Bearer <session token>
   ▼
FastAPI  (HostGuard, CORS, security headers, sign-in rate limit)
   │
   ├── conversations, drafts, AI proposals ───── AI provider (Ollama); output is untrusted data
   ├── versions + approvals (hash chain, append-only)
   ├── memory + assistant (context only, never authority)
   ├── audit (read-only views and exports)
   │
   └── Authorization Gateway (deterministic rules, append-only decisions, reservations)
          │  only after ALLOW, and only on an explicit "Create & send"
          ▼
       executor ──HTTPS──> PayPal Sandbox Invoicing API v2

SQLite (stdlib sqlite3, numbered migrations, triggers for append-only tables)
```

| Component | Where | Role |
|---|---|---|
| API and auth | `backend/app/api/`, `backend/app/identity/` | Routes, sessions, project isolation, rate limiting |
| Agreements | `backend/app/agreements/` | Drafts, validation, AI term proposals, frozen versions, approvals, chain verification |
| Gateway | `backend/app/gateway/` | ALLOW/BLOCK rules, the decision log, reservations, the PayPal executor |
| PayPal client | `backend/app/paypal/` | Sandbox-only configuration and the REST client; imported only by the gateway |
| Braintree client | `backend/app/braintree_client/` | Sandbox-only wrapper around the official Braintree SDK; imported only by the gateway |
| Memory and assistant | `backend/app/memory/`, `backend/app/retrieval/`, `backend/app/agents/` | Context, retrieval and evidence-grounded answers; never read by the gateway |
| Audit | `backend/app/audit/` | The timeline, decision audit and exports, built from database records |
| Frontend | `frontend/src/` | Workspace tabs: Agreement, Memory, Payments, Audit, Ask ProofPay |

## Core security principles

1. The LLM cannot authorize payments.
2. The Authorization Gateway is the sole authority for ALLOW/BLOCK decisions.
3. The Payment Agent cannot directly access PayPal credentials or APIs.
4. Memory is contextual information, not authorization.
5. Conversation messages cannot replace bilateral human approval.
6. Only approved and frozen agreement versions establish payment authority.
7. PayPal Sandbox is called only after a successful gateway decision.
8. Financial calculations must use deterministic code and `Decimal` arithmetic.

## Trust hierarchy (data, not authorization)

When ProofPay shows or uses information, it ranks sources like this:

1. Bilateral approval records and fully approved frozen agreement versions
2. Other structured system records (frozen versions awaiting approval, the draft)
3. Human conversation
4. AI-extracted memories
5. AI-generated proposals and assumptions

This ordering is a data-trust model. It is not a substitute for authorization checks. Payment authority comes only from the gateway, and the gateway reads only item 1.

## Setup on Windows (fresh clone)

You need:
- Git
- Python 3.13, with the `py` launcher
- Node.js 20 or newer (tested with Node 24)
- optionally, [Ollama](https://ollama.com) for the AI features
- optionally, a PayPal Developer account for Sandbox credentials

All commands are for PowerShell. Run them from the repository root unless a step says otherwise.

### 1. Clone and configure

```powershell
git clone https://github.com/WajeehaKhalid16/ProofPay.git
cd ProofPay
Copy-Item .env.example .env
```

The defaults work for local development, with AI and PayPal turned off. `.env` is git-ignored; never commit it. Only variables starting with `VITE_` reach the browser, so never give a secret that prefix.

### 2. Backend (terminal 1)

```powershell
cd backend
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:app --reload
```

The API runs at http://127.0.0.1:8000. Check it at http://127.0.0.1:8000/api/health.

**SQLite and migrations:**
- On first start, the database is created at `data/proofpay.db`, or at `DATABASE_PATH` if set.
- Pending migrations from `backend/app/db/migrations/` are applied automatically, in order, each in its own transaction. There is no separate migrate command.
- Databases from earlier phases are upgraded in place.

### 3. Frontend (terminal 2)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. The "System status" card shows whether the backend answered. If it says "Backend unavailable", start the backend and click "Check again".

### 4. Optional: Ollama (AI features)

```powershell
ollama pull llama3.2:3b
```

Then set these in `.env` and restart the backend:

```
LLM_PROVIDER=ollama
OLLAMA_BASE_URL=http://localhost:11434
LLM_MODEL=llama3.2:3b
```

- **What AI is used for:** term proposals, memory extraction, general assistant questions and the Payment Agent.
- **Without AI, these still work:** manual drafting, freezing, approval, invoice requests, the audit, and agreement questions, which are answered from records.
- **Without AI, these stop:** general questions abstain, and the Payment Agent reports that AI is not configured.

### 5. Optional: PayPal Sandbox

ProofPay uses the PayPal Developer Platform's free Sandbox: the OAuth 2.0 client-credentials flow and the Invoicing API v2 at `https://api-m.sandbox.paypal.com`. Never paste credentials into chat tools, issues or commits; they go in `.env` only.

**A. Sandbox accounts and app**

1. Sign in at https://developer.paypal.com/dashboard/ and make sure the **Sandbox** toggle is on.
2. Under **Testing Tools → Sandbox Accounts**, note two accounts. PayPal creates a default pair; you can create more.
   - a **Business** account: the merchant that sends invoices
   - a **Personal** account: the customer who receives and pays them
3. Under **Apps & Credentials**, with **Sandbox** selected, create an app (type Merchant) linked to the Business account.
4. In the app's settings, make sure **Invoicing** is ticked under features.

**B. Configure and check**

5. Put the app's credentials in `.env`:

   ```
   PAYPAL_ENVIRONMENT=sandbox
   PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com
   PAYPAL_CLIENT_ID=<Sandbox client id>
   PAYPAL_CLIENT_SECRET=<Sandbox secret>
   ```

6. Check them with one real authentication request. It prints no secret and no token:

   ```powershell
   cd backend
   .venv\Scripts\python -m app.cli paypal-check
   ```

   Expect `Target: PayPal Sandbox API api-m.sandbox.paypal.com` and `Authentication: OK`. A wrong id or secret gives `Authentication: FAILED (HTTP 401)`.
7. Restart the backend. The Payments tab should say that invoices are created in the PayPal Sandbox.

**C. Verify the real integration (one invoice)**

8. With the backend running, from the repository root:

   ```powershell
   backend\.venv\Scripts\python scripts\sandbox_verify.py --client-email <Sandbox Personal account email>
   ```

   The script uses ProofPay's own API and creates exactly one invoice:
   - It approves a one-milestone agreement ("5 pages", 500.00 USD).
   - It sends a 700.00 request, which the gateway must BLOCK without any PayPal call.
   - It sends the 500.00 request, clicks "Create & send" once, and checks that a second click is refused.
   - It reads the invoice back from PayPal and compares it with ProofPay's record.

   Add `--cancel` to cancel the invoice at PayPal at the end. Results are saved under `sandbox-results/` (git-ignored), with the client email masked.

   The script refuses to run unless the backend's target is the real PayPal Sandbox.
9. Confirm it independently in PayPal:
   - Sign in at https://www.sandbox.paypal.com with the **Business** account and find the invoice number the script printed (`PP-…`) under Invoicing.
   - Sign in with the **Personal** account, or open that account's emails under **Testing Tools → Sandbox Notifications** in the dashboard, to see the invoice the customer received.
10. Optional: pay the invoice with the Personal account, then click **Refresh status** in ProofPay. Only then should it show `PAID`.

**D. In the app**

- Sign in as the **client** and set the invoice email to the Sandbox **Personal** account's email. It becomes part of the next frozen version, which both parties must approve.
- Request an invoice as the freelancer and click **Create & send**.
- **Refresh status** reads the invoice from PayPal and shows when it was last synchronized.

**Webhooks** are optional. Without them, "Refresh status" polls PayPal. To use them:
- Expose `POST /api/paypal/webhook` at a public HTTPS URL, and add that host to `ALLOWED_HOSTS`.
- Create a webhook in the Sandbox app.
- Set `PAYPAL_WEBHOOK_ID` to its id.

Live PayPal is refused: `PAYPAL_ENVIRONMENT` must be `sandbox`, and live hosts are rejected.

### 6. Optional: Braintree Sandbox (a PayPal service)

Braintree lets the client pay an authorized invoice inside ProofPay. ProofPay uses the official Braintree server SDK, fixed to the Sandbox environment, with Braintree's published test cards. No real card and no real money are involved.

1. Sign in at https://sandbox.braintreegateway.com. Under the gear icon, open **API**, and view (or generate) an API key. Note the **Merchant ID**, **Public Key** and **Private Key**.
2. Put them in `.env`, and nowhere else:

   ```
   BRAINTREE_ENVIRONMENT=sandbox
   BRAINTREE_MERCHANT_ID=<Sandbox merchant id>
   BRAINTREE_PUBLIC_KEY=<Sandbox public key>
   BRAINTREE_PRIVATE_KEY=<Sandbox private key>
   ```

3. Check them with one real request. It prints no key:

   ```powershell
   cd backend
   .venv\Scripts\python -m app.cli braintree-check
   ```

   Expect `Authentication: OK` and at least one merchant account in the agreement's currency (the default Sandbox account is USD).
4. Restart the backend. The Payments tab should say that payments are charged in the Braintree Sandbox.
5. Verify the real integration with one transaction. With the backend running, from the repository root:

   ```powershell
   backend\.venv\Scripts\python scripts\braintree_sandbox_verify.py --decline-first
   ```

   Through ProofPay's own API, the script:
   - approves a 500.00 USD agreement
   - shows that a 700.00 request is BLOCKED without any Braintree call
   - has the client try the declined test card, which charges nothing
   - has the client pay 500.00 with the test Visa
   - checks that a second payment is refused
   - reads the transaction back from Braintree

   It refuses to run without working Sandbox keys. Results are saved under `sandbox-results/` (git-ignored).
6. Confirm it independently: in the Braintree Sandbox control panel, open **Transactions** and search for the transaction id the script printed.

**In the app:** after the gateway allows a request, the **client** sees "Pay with Braintree Sandbox…" on the authorized invoice, chooses a test card, and confirms. The freelancer cannot pay on the client's behalf. An invoice already sent to PayPal cannot also be paid through Braintree, and the reverse.

## Configuration reference

The backend reads every variable from `.env` or the environment. The `VITE_` variables are read by Vite instead.

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `development` | Label only |
| `DATABASE_PATH` | `data/proofpay.db` | SQLite file; relative paths resolve against the repository root |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Browser origins allowed to call the API |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` | Accepted `Host` headers, a guard against DNS rebinding; others get 400 `INVALID_HOST` |
| `SESSION_TTL_HOURS` | `12` | Lifetime of a session token |
| `LLM_PROVIDER` | `ollama` | `ollama` or `none` |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server |
| `LLM_MODEL` | empty | Model name; AI stays off while this is empty |
| `LLM_TIMEOUT_SECONDS` | `120` | Timeout for each AI request |
| `PAYPAL_ENVIRONMENT` | `sandbox` | Only `sandbox` is accepted |
| `PAYPAL_BASE_URL` | `https://api-m.sandbox.paypal.com` | Sandbox API host. A local `http://127.0.0.1:<port>` is accepted for a local test server, and labelled as one |
| `PAYPAL_CLIENT_ID` / `PAYPAL_CLIENT_SECRET` | empty | Sandbox app credentials; when empty, PayPal is off (`PAYPAL_NOT_CONFIGURED`) |
| `PAYPAL_TIMEOUT_SECONDS` | `20` | Timeout for each PayPal call; a timeout marks the operation `UNKNOWN` until it is reconciled |
| `PAYPAL_WEBHOOK_ID` | empty | Enables `POST /api/paypal/webhook` |
| `BRAINTREE_ENVIRONMENT` | `sandbox` | Only `sandbox` is accepted |
| `BRAINTREE_MERCHANT_ID` / `BRAINTREE_PUBLIC_KEY` / `BRAINTREE_PRIVATE_KEY` | empty | Braintree Sandbox API keys; when empty, Braintree is off (`BRAINTREE_NOT_CONFIGURED`) |
| `BRAINTREE_TIMEOUT_SECONDS` | `20` | Timeout for each Braintree call; a timeout marks the payment `UNKNOWN` until it is reconciled |
| `VITE_DEV_BACKEND_URL` | `http://127.0.0.1:8000` | Where the Vite dev server forwards `/api` requests |
| `VITE_API_BASE_URL` | empty | Set only to call the API on another origin |

## Tests

```powershell
cd backend
.venv\Scripts\python -m pytest
```

```powershell
cd frontend
npm test
npm run build
```

- **Backend tests** use a temporary database and never read your `.env`. They need no AI model, PayPal account or network.
- **Frontend tests** use Node's built-in test runner, with no extra packages.

### Testing levels

| Level | What it is | What it proves | Status |
|---|---|---|---|
| A. Mocked | `backend/tests/fake_paypal.py`, an in-memory stand-in for PayPal's Invoicing v2 API built from PayPal's published schema, plus a fake AI provider | Gateway rules, the state machine, idempotency, reconciliation, webhook handling, and failure paths (bad credentials, rate limits, timeouts, connection failures, 4xx and 5xx, mismatched answers) | Runs on every `pytest` |
| B. Local fake server | A small HTTP server imitating the PayPal endpoints and a fake Ollama server, used with the real backend over HTTP. `scripts/sandbox_verify.py --dry-run-local` runs against it | Real HTTP transport, timeouts, the browser flow | Run by hand during development (the fake servers are not shipped) |
| C. Real PayPal Sandbox | `python -m app.cli paypal-check` and `scripts/sandbox_verify.py`, with your own Sandbox credentials against `api-m.sandbox.paypal.com` | That PayPal accepts the credentials and the invoice requests, and that ProofPay's records match PayPal's | **Not yet run**: see below |

Braintree has the same levels: `backend/tests/fake_braintree.py` and `tests/integration/test_braintree.py` are mocked (level A), and `python -m app.cli braintree-check` with `scripts/braintree_sandbox_verify.py` are the real Sandbox (level C). There is no Braintree fake server.

Level A and B results are never presented as PayPal's:
- The backend reports its target as `sandbox` or `local_test_server` (`GET /api/paypal/status`).
- The UI shows "LOCAL TEST SERVER · not PayPal" when a local server is configured.
- Every invoice's audit trail records which API it was created at.

### Real Sandbox verification results

**Not verified yet.** No `.env` with Sandbox credentials existed while this was built, so no request has been sent to PayPal, and there is no real invoice id or PayPal status to report. The verification command and script are ready; follow [PayPal Sandbox](#5-optional-paypal-sandbox), steps 5 to 9, and record the result here:

| Item | Result |
|---|---|
| OAuth authentication (`paypal-check`) | not run |
| Invoice created and sent (PayPal invoice id) | not run |
| Status read back from PayPal | not run |
| Blocked request made no PayPal call | not run against the real Sandbox (passes at levels A and B) |
| Invoice seen in the Sandbox Business account | not run |
| Braintree: authentication (`braintree-check`) | not run |
| Braintree: Sandbox transaction (transaction id, status) | not run |
| Braintree: transaction seen in the Sandbox control panel | not run |

## Demo

### Automated walkthrough (repeatable)

With the backend running:

```powershell
backend\.venv\Scripts\python scripts\demo_walkthrough.py
```

The script creates a new project and runs 17 steps through the real API:

1. Create the two identities.
2. Sign each one in, in a separate session.
3. Hold the conversation.
4. The client sets their invoice email.
5. Create the draft.
6. Freeze v1.
7. The freelancer approves.
8. The client approves, separately.
9. An in-range request is ALLOWED, with every check shown.
10. Nothing is sent before "Create & send".
11. An over-limit request from the AI agent is BLOCKED. No invoice operation is created and PayPal is not called.
12. "Create & send" uses real Sandbox credentials if they are set, and otherwise shows `PAYPAL_NOT_CONFIGURED`.
13. Freeze v2 with a raised limit.
14. The old limit still applies before v2 is approved.
15. Both parties approve v2.
16. The raised limit applies.
17. Verify the chain, timeline and decision audit, and recompute the checksum of a JSON export.

- **Repeatable:** every run gives the same outcomes. Only ids and timestamps change.
- **Output:** it prints both demo access keys, so you can open the project in the browser, and saves the export under `demo-output/` (git-ignored).
- **Without AI:** step 11 sends the same request directly and says so.

### Manual walkthrough

1. **Create a workspace** on the home page. Copy both access keys; they are shown once.
2. **Open two identities.** Click "Open as freelancer" in this tab, and "Open as client in a new tab" for the other.
3. **Talk.** Post messages from both tabs. Each message records its author.
4. **Invoice email.** As the client, set your invoice email in the Payments tab.
5. **Draft.** In the Agreement tab, write the terms, or click "Propose terms from conversation" (needs AI). Fix every check, then save.
6. **Freeze and approve.** Click "Freeze draft…", then approve version 1 in the freelancer tab and again in the client tab.
7. **Request.** As the freelancer, choose a milestone in the Payments tab and submit it. The decision card shows ALLOW or BLOCK, the version and hash used, and every check.
8. **Overreach.** Use "Ask agent" with an amount above the milestone (needs AI), or submit one by hand. It is BLOCKED, and nothing goes to PayPal.
9. **Send.** Click "Create & send" on the authorized invoice (needs Sandbox credentials).
10. **Change terms.** Edit the draft and freeze version 2. Version 1 still governs until both parties approve version 2.
11. **Audit.** Open the Audit tab to see:
    - chain verification
    - versions with their approvals
    - decision details
    - the timeline
    - exports

    The "Audit trail" links in Payments jump straight to a decision.

A timed presentation script is in [`docs/demo-script.md`](docs/demo-script.md).

## API

The backend serves interactive API documentation (OpenAPI / Swagger UI) at **http://127.0.0.1:8000/docs**, and the raw schema at `/openapi.json`.

Draft writes marked **(If-Match)** require `If-Match: "<revision>"`. Every `/api/projects/{id}/…` route and `GET /api/projects` require `Authorization: Bearer <session token>` for a participant of that project. Without one they return 401; other projects return 404.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness check |
| GET | `/api/ai/status` | Whether AI extraction is configured (no URLs or secrets) |
| POST | `/api/projects` | Create a workspace with its two participants; returns both access keys once (201) |
| POST | `/api/sessions` | Exchange an access key for a session token (201) |
| GET / DELETE | `/api/session` | Current participant / sign out |
| GET | `/api/projects` | The session's own project |
| GET | `/api/projects/{id}` | Get the workspace and its participants |
| GET | `/api/projects/{id}/messages` | Conversation, oldest first; `?limit=&before=` pages back |
| POST | `/api/projects/{id}/messages` | Post as the signed-in participant (201) |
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
| POST | `/api/projects/{id}/draft/from-version/{n}` | Copy version n's terms into the draft (version unchanged) **(If-Match)** |
| POST | `/api/projects/{id}/versions` | Freeze the draft into the next version; body `{"confirm": true}` **(If-Match)** |
| GET | `/api/projects/{id}/versions` | Version history with statuses |
| GET | `/api/projects/{id}/versions/{n}` | Frozen snapshot, canonical JSON, hashes, approvals, `can_approve` for this participant |
| GET | `/api/projects/{id}/versions/verify` | Recompute and verify the hash chain |
| GET | `/api/projects/{id}/versions/{n}/approvals` | Approvals of version n |
| POST | `/api/projects/{id}/versions/{n}/approvals` | Approve version n as yourself; body `{"confirm": true, "content_hash": "…"}` |
| GET | `/api/projects/{id}/agreement/status` | Authoritative status: draft only, awaiting, partially or fully approved |
| GET | `/api/projects/{id}/agreement/approved` | Latest fully approved version (404 `NO_APPROVED_AGREEMENT` if none) |
| GET | `/api/projects/{id}/memories` | Memories (`?status=&category=`) |
| GET | `/api/projects/{id}/memories/search?q=` | Active memories ranked by relevance |
| POST | `/api/projects/{id}/memories/extract` | AI proposes candidate memories; the server checks and stores them as candidates |
| POST | `/api/projects/{id}/memories/review` | Accept or reject candidates `{"accept": […], "reject": […]}` |
| GET | `/api/projects/{id}/memories/{mid}` | One memory with its sources |
| GET | `/api/projects/{id}/memories/{mid}/history` | Supersession chain and event log |
| POST | `/api/projects/{id}/assistant/ask` | Evidence-grounded answer or abstention `{"question": "…"}` |
| GET | `/api/projects/{id}/assistant/turns` | Previous questions and answers |
| GET | `/api/projects/{id}/assistant/turns/{tid}/evidence` | Re-read an answer's evidence from the database |
| PUT | `/api/session/billing-email` | Set your own invoice email (frozen into the next version) |
| GET | `/api/projects/{id}/payments/balances` | Approved, reserved or invoiced, and remaining amounts per milestone |
| POST | `/api/projects/{id}/payments/requests` | Submit an invoice request to the gateway; always records ALLOW or BLOCK (201) |
| GET | `/api/projects/{id}/payments/decisions` (`/{decision_id}`) | Gateway decision log |
| GET | `/api/projects/{id}/payments/invoices` (`/{op_id}`) | Invoice operations, with event history |
| POST | `/api/projects/{id}/payments/invoices/{op_id}/submit` | Create and send at PayPal Sandbox (freelancer; `{"confirm": true}`) |
| POST | `/api/projects/{id}/payments/invoices/{op_id}/refresh` | Sync status from PayPal (reconciles `UNKNOWN`) |
| POST | `/api/projects/{id}/payments/invoices/{op_id}/cancel` | Cancel and release the reservation (freelancer; `{"confirm": true}`) |
| POST | `/api/projects/{id}/payments/agent` | Payment Agent: proposes one request to the gateway |
| POST | `/api/projects/{id}/payments/invoices/{op_id}/braintree/pay` | Pay an authorized invoice in the Braintree Sandbox (client; `{"confirm": true, "test_card": "visa"}`) |
| POST | `/api/projects/{id}/payments/invoices/{op_id}/braintree/refresh` | Read the transaction status from Braintree (reconciles `UNKNOWN`) |
| GET | `/api/projects/{id}/payments/braintree/check` | One real request to the Braintree Sandbox; reports whether the keys work |
| GET | `/api/braintree/status` | Whether Braintree Sandbox is configured, and how many Braintree calls this process has made (no keys) |
| GET | `/api/paypal/status` | Whether PayPal is configured, the target (`sandbox` or `local_test_server`) and how many PayPal API calls this process has made (no secrets) |
| POST | `/api/paypal/webhook` | PayPal webhook (signature verified with PayPal) |
| GET | `/api/projects/{id}/payments/decisions?version_no=n` | Decisions made under one agreement version |
| GET | `/api/projects/{id}/audit/timeline?offset=&limit=` | Unified audit timeline (recorded events only, stable order, max 200 per page) |
| GET | `/api/projects/{id}/audit/decisions/{decision_id}` | One decision with its version, approvals, approved condition, reservation and PayPal status |
| GET | `/api/projects/{id}/audit/export?format=json` | Full audit export with a SHA-256 manifest |
| GET | `/api/projects/{id}/audit/export?format=csv&table=` | One table as CSV: `decisions`, `invoices`, `versions` or `timeline` |

Braintree errors: `NOT_PAYER` (403), `PROVIDER_MISMATCH` / `RECONCILE_TOO_EARLY` (409), `BRAINTREE_CURRENCY_UNSUPPORTED` (422), `BRAINTREE_ERROR` / `BRAINTREE_MISMATCH` (502), `BRAINTREE_NOT_CONFIGURED` (503).
Payment errors: `NOT_INVOICER` (403), `INVOICE_NOT_FOUND` / `DECISION_NOT_FOUND` (404), `OPERATION_STATE_CONFLICT` / `OPERATION_IN_PROGRESS` (409), `PAYPAL_ERROR` (502), `PAYPAL_NOT_CONFIGURED` / `WEBHOOK_NOT_CONFIGURED` (503), `WEBHOOK_SIGNATURE_MISSING` / `WEBHOOK_SIGNATURE_INVALID` (400).
Auth errors: `TOO_MANY_ATTEMPTS` (429), `AUTH_REQUIRED` / `SESSION_INVALID` / `SESSION_EXPIRED` / `INVALID_ACCESS_KEY` (401), `ROLE_MISMATCH` (403), `PROJECT_NOT_FOUND` (404).
Draft errors: `REVISION_REQUIRED` (428), `REVISION_CONFLICT` (409), `CANNOT_APPLY_SUM` (422), `NOTHING_TO_REVIEW` (422).
Version errors: `DRAFT_INCOMPLETE` (422), `VERSION_UNCHANGED` (422), `VERSION_NOT_FOUND` (404), `ALREADY_APPROVED` / `HASH_MISMATCH` / `VERSION_SUPERSEDED` (409).
Extraction and memory errors: `AI_NOT_CONFIGURED` (503), `AI_UNAVAILABLE` (503), `AI_INVALID_OUTPUT` (502), `NO_CONVERSATION` (422), `MEMORY_NOT_CANDIDATE` (422).

## AI disclosure

- **AI in the product:** a local model served by Ollama (for example `llama3.2:3b`) proposes agreement terms, extracts memories, answers general questions and runs the Payment Agent. Its output is always treated as untrusted data and checked by code. It never authorizes, creates or sends an invoice.
- **AI used to build it:** the code, tests and documentation were written with Claude Code (Anthropic's Claude models) under the author's direction and review.

## Security and limitations

[`docs/security-review.md`](docs/security-review.md) has the full threat model, the mitigations with the tests that cover them, and the known gaps. In short:

- **Authority:** only the deterministic gateway decides, using the latest version approved by both parties. AI output, memory, drafts and browser input are never authority.
- **Records:** versions, approvals, decisions and operation events are append-only, enforced by database triggers. The hash chain makes edits to versions detectable.
- **Hardening:**
  - project isolation (other projects answer 404)
  - identity taken from the session
  - parameterized SQL
  - PayPal links kept only if they are `https`
  - CSV formula neutralization
  - security headers on API responses
  - Host and CORS allowlists
  - sign-in rate limiting
  - PayPal secrets kept in the backend
- **Not production security:**
  - Demo access keys stand in for accounts.
  - Session tokens live in browser storage.
  - Anyone with access to the SQLite file can edit it.

  No security review can make this system perfectly secure.

### Current limitations

- **Authentication:** demo identities only; see Phase 3 for what they do and do not guarantee.
- **PayPal Sandbox not verified against the real service:** no Sandbox credentials were available while building. The PayPal client was tested against a mocked HTTP API built from PayPal's published Invoicing v2 schema, and against a local fake PayPal server, but not against the real Sandbox. Run the walkthrough with your own Sandbox credentials before relying on it.
- **Reconciliation relies on PayPal's invoice search:** if the search has not indexed a just-created invoice yet, a retry is refused by PayPal as a duplicate number and the operation stays `UNKNOWN` until the search finds it.
- **Braintree test cards only:** payments use Braintree's Sandbox test payment methods chosen from a list. There is no card form (Drop-in UI), so no card data is ever entered or handled.
- **License:** none chosen yet; the hackathon requires an open-source license in the repository.
- **Refunds:** refunded invoices keep the state `PAID`, with `paypal_status` showing the refund. Refunds do not release reservations.
- **Partial payments** are shown through `paypal_status` (`PARTIALLY_PAID`) while the state stays `SENT`.
- **Invoicer:** the PayPal account behind the credentials is the invoicer, so the freelancer's PayPal identity is configuration, not part of the agreement.
- **Not reversible:** a gateway decision cannot be undone. A wrong ALLOW is corrected by cancelling its invoice, which releases the amount.
- **Approvals:** they cannot be withdrawn; a change of mind means freezing a new version.
- **Retrieval** is keyword-based, so questions phrased with different words than the conversation may find nothing and abstain.
- **AI provider:** the hosted free-tier provider is not implemented; only Ollama is.
- The AI checks are simple rules, not language understanding:
  - They remove amounts written in words ("five hundred"), shorthand ("500k") and European formats ("1.250,00"); a person must enter these.
  - They can't tell which milestone an amount belongs to, or whether a price was later withdrawn. They only flag possible conflicts.
  - Text terms (scope, deliverables, legal terms) are not checked at all.
- Provenance can't detect AI text that a person retyped, or a client that saves AI values without naming the proposal. Those values are recorded as `manual`. "Manual" does not identify who made the change.
- A loaded proposal is kept only in the editor until saved. Reloading the page discards it; the stored proposal and the assistant note remain.
- **Mocked model only:** term proposals, memory extraction and assistant answers were tested with a mocked model, not with a real Ollama model.
- **No limits on model load:** the term-proposal transcript is not size-limited (memory extraction sends at most the newest 200 human messages), and concurrent AI requests are not limited.
- **Audit timeline:** it shows only recorded events. Intermediate draft revisions, sign-ins and conversation messages are not part of it, and the UI says so.
- **Audit export:** a convenience copy with a SHA-256 checksum, not a signature or a legal certificate. Anyone can recompute the checksum after editing the file.

## Design details

The sections below record how each part works, phase by phase.

## Scope

**Original scope** (`CONTEXT.md` section 14): two demo users and a shared conversation; AI term extraction with human review and approval; hash-chained versions and approvals; the Authorization Gateway; PayPal Sandbox invoice creation; a payment agent that calls `request_invoice`; a verification page with decision log; a prompt-injection test.

**Added 9 Nov 2026** (`CONTEXT.md` section 0): persistent conversation history; long-term memory; semantic memory retrieval; evidence-grounded AI responses; source references and provenance; abstention when reliable evidence is insufficient; hallucination-resistant AI behavior. Phase 4 implements these, with keyword retrieval instead of semantic embeddings (see Phase 4 below). They inform and explain; they never take part in authorization.

## Phase 7: verification and audit

- **Verification** (Audit tab):
  - The chain status is fetched from `GET /versions/verify` every time. The UI never shows a hardcoded "verified".
  - Each version shows:
    - its hash
    - its previous hash, linked to the version it points at
    - who froze it
    - each party's approval, with a timestamp
  - The **latest fully approved** version is labelled *Authoritative*. A newer frozen version that is not yet agreed is labelled *Latest frozen, not yet agreed*.
- **Decision audit** (`GET /audit/decisions/{id}`) shows:
  - the request, the requester and the source
  - ALLOW or BLOCK, the primary and all reason codes, and every check with its detail
  - the exact version and hash used, with its approvals
  - the approved condition the request was compared with: the milestone amount, the total and the recipient
  - the reservation and its status, and the invoice operation with its event history
  - the PayPal id and link, with the status source marked *Read from PayPal* or *Local ProofPay status*
- **Navigation** between records:
  - from a version to its decisions
  - from an invoice ("Audit trail") to its decision, and on to the version
  - from a blocked request to its reason and the approved condition
- **Timeline** (`GET /audit/timeline`):
  - It contains recorded events only, from: projects, identities, drafts, versions, approvals, gateway decisions, invoice operation events, verified webhooks and memory events.
  - The order is stable (timestamp, then source, then id), with offset pagination.
  - Each event carries a source and an actor label.
  - The response lists what is not recorded. Nothing is reconstructed.
- **Export** (`GET /audit/export`):
  - JSON comes with a manifest: the format, project id, generation time, record counts, and a SHA-256 of the canonical `content`.
  - CSV exports one table at a time.
  - Exports leave out access keys, session tokens, their hashes, and PayPal credentials.


## Phase 9: Braintree Sandbox payments

Braintree is a second way to complete a gateway-authorized operation. PayPal Invoicing sends the client a payment request; Braintree charges a Sandbox test card inside ProofPay.

```
gateway ALLOW -> authorized operation -> client confirms "Pay" -> Braintree Sandbox sale -> PAID
gateway BLOCK -> no operation exists  -> nothing can be paid; Braintree is never called
```

- **Same authority:** `app/gateway/braintree_executor.py` acts only on an operation the gateway created for an ALLOW. The amount, currency and order id are read from that operation; the request body carries only the confirmation and the choice of test card.
- **Who confirms:** the client, as the payer, with their own session. The AI Payment Agent has no route to Braintree, and import-boundary tests keep the SDK inside `app/braintree_client/`, which only the gateway imports.
- **Sandbox only:** the SDK environment is fixed to Sandbox in code, and any other `BRAINTREE_ENVIRONMENT` is refused.
- **What is charged:** one of Braintree's published Sandbox test payment methods (approved Visa, approved Mastercard, or a card the processor declines).
- **Outcomes:**
  - **Accepted:** the operation becomes `PAID`, with the Braintree transaction id and status.
  - **Declined or refused** (including rejected keys and rate limits): nothing was charged, so the operation returns to `AUTHORIZED` and can be tried again.
  - **Timeout or server error:** the operation becomes `UNKNOWN` and keeps its reservation. Before any retry, ProofPay searches Braintree by order id and adopts an existing successful transaction. For the first 60 seconds it will not conclude that nothing was charged, because Braintree's search may not have caught up.
  - **A transaction whose amount or currency differs** from the authorization is never marked paid.
- **Status:** "Refresh Braintree status" reads the transaction from Braintree. A voided or settlement-declined transaction marks the operation `FAILED` and releases the reservation.
- **Audit:** every Braintree answer (sale, decline, lookup) is stored append-only in `braintree_transactions` with:
  - the transaction id, amount, currency, status and processor response
  - a timestamp
  - the gateway decision that authorized it

  It appears in the decision audit, the timeline and the export. Keys, payment method nonces and full card numbers are never stored.
- **Currency:** the Sandbox account needs a merchant account in the agreement's currency; otherwise the payment is refused before anything is charged.

## Phase 5: deterministic Authorization Gateway

The trust boundary:

```
Human participants -> frozen agreement version -> bilateral approvals
  -> deterministic Authorization Gateway -> authorized invoice operation -> PayPal Sandbox API
```

### What the gateway does

- **Only authority:** the gateway (`backend/app/gateway/`) is the only component that decides ALLOW or BLOCK, and the only code that can reach PayPal. No language model is involved in any decision.
- **Only source:** its single source of truth is the latest version approved by both parties, read from the database inside the decision's own transaction.
  - A newer version with only one approval does not replace an approved older one.
  - The gateway never reads drafts, conversation, memories, AI proposals, assistant output, or totals and approval states sent by the browser. Import-boundary tests enforce this.
- **Request schema:** `POST /payments/requests` accepts exactly these fields: `milestone_id`, `amount` (an ASCII decimal string greater than 0; JSON numbers are rejected), `currency`, `payee_participant_id`, `idempotency_key` and an optional `description`. Anything else (`decision`, `version_no`, `content_hash`, `approved`…) gets 422. The gateway finds the authoritative version itself.

### Rules, all in code

Every check is recorded with pass or fail and a detail. When several fail, the primary reason is chosen in this order:

| Code | Blocks when |
|---|---|
| `INVALID_REQUEST` | A Payment Agent proposal does not fit the request schema |
| `DUPLICATE_REQUEST` | The idempotency key was already used in this project; nothing new is reserved |
| `REQUESTER_NOT_INVOICER` | The requester is not the freelancer, who is the invoicer |
| `NO_FROZEN_VERSION` / `NO_APPROVED_VERSION` | Nothing is frozen, or nothing is approved by both parties |
| `INVALID_HASH_CHAIN` | The version chain fails verification |
| `UNKNOWN_MILESTONE` | The milestone is not in the authoritative version |
| `CURRENCY_MISMATCH` / `INVALID_AMOUNT` | Wrong currency, or precision not allowed for the currency |
| `PAYEE_MISMATCH` | The payee is not the approved client |
| `RECIPIENT_DETAILS_MISSING` | The approved version has no client invoice email (see below) |
| `MILESTONE_AMOUNT_EXCEEDED` | The amount is above the approved milestone amount |
| `MILESTONE_ALREADY_BILLED` / `MILESTONE_BALANCE_EXCEEDED` | The milestone is fully used, or the amount exceeds what remains of it |
| `AMOUNT_EXCEEDS_TOTAL` / `AGREEMENT_BALANCE_EXCEEDED` | The amount is above the approved total, or above what remains of it |

### Accounting and the audit log

- **Reservations:** an ALLOW creates an invoice operation in state `AUTHORIZED`, which reserves the amount.
  - A reservation lasts until the operation is `FAILED` or `CANCELLED`.
  - `UNKNOWN` (an ambiguous PayPal call) keeps it, so an uncertain invoice is never billed twice.
  - Balances are summed per milestone id across all versions, so work billed under v1 still counts after v2 is approved.
- **One transaction:** evaluation, the decision record and the reservation are a single `BEGIN IMMEDIATE` transaction, so concurrent requests are serialized. A unique index also allows at most one ALLOW per idempotency key.
- **Audit log:** every decision, ALLOW or BLOCK, is stored in `gateway_decisions` with:
  - the requested fields, decision, primary and all reason codes, explanation and every check
  - the version and hash used, the requester, the source (participant or Payment Agent), the idempotency key and any duplicate link

  Decisions are append-only (database triggers), and no API edits them.

### Recipient email

The PayPal invoice recipient must be part of what both parties approved:
- The client sets their own invoice email (`PUT /api/session/billing-email`); no one else can set it.
- Freezing copies both participants' emails into the snapshot (canonical schema `proofpay.agreement.v2`; v1 snapshots remain valid).
- The gateway uses the email from the approved version, not the live profile. Changing the email therefore needs a new version approved by both.
- If the approved version has no email, requests are blocked with `RECIPIENT_DETAILS_MISSING`, and nothing is made up.

### Payment Agent

`POST /payments/agent` (Payments tab, "Ask agent"):
- **Tool and context:** the AI's only tool is `request_invoice`. It sees read-only context: approved milestones, remaining balances, the client participant id and invoice states. It never sees recipient emails or PayPal.
- **Strict output:** its output must match a strict schema with no field for a decision. Extra fields such as `decision` or `approved`, or other actions such as `send_invoice`, make the output invalid (502). Proposed fields are re-validated by the request schema; invalid ones are logged as `INVALID_REQUEST`.
- **Gateway decides:** the gateway then evaluates the request like any other. The idempotency key is generated by the server.
- **What is shown:** the outcome text comes from the server's reading of the gateway decision, and the model's note is labelled "AI note, not a confirmation".
- **What it cannot do:** the agent cannot create, send or cancel invoices, cannot touch drafts, versions or approvals, and has no import path to PayPal (enforced by tests).

## Phase 6: PayPal Sandbox invoicing

### How invoices are sent

- **Explicit action:** after an ALLOW, the freelancer clicks "Create & send" (`POST /payments/invoices/{id}/submit`). Only `app/gateway/executor.py` calls PayPal, and only for an operation the gateway authorized.
- **Approved values only:** the amount, currency, milestone, recipient and description come from the operation, which copied them from the approved version. Nothing comes from a draft or the AI.
- **Endpoints used** (checked against PayPal's published Invoicing v2 OpenAPI schema):
  - `POST /v1/oauth2/token` (client credentials)
  - `POST /v2/invoicing/invoices` (with `Prefer: return=representation`)
  - `POST /v2/invoicing/invoices/{id}/send`
  - `GET /v2/invoicing/invoices/{id}`
  - `POST /v2/invoicing/invoices/{id}/cancel`
  - `DELETE /v2/invoicing/invoices/{id}` (drafts)
  - `POST /v2/invoicing/search-invoices` (by `invoice_number`)
  - `POST /v1/notifications/verify-webhook-signature`
- **The invoice:** one `AMOUNT` line item, the client as primary recipient, a unique `invoice_number` (`PP-` plus the operation id, at most 25 characters), and a note with the agreement version and hash.

### Operation states

`AUTHORIZED → CREATING → CREATED → SENDING → SENT → PAID`, plus `FAILED`, `CANCELLED` and `UNKNOWN`. Every change is logged in `invoice_operation_events`.
- **Before each PayPal call,** the in-flight state is saved first.
- **A definite 4xx** marks the operation `FAILED`, which releases the reservation. There are two exceptions:
  - Rejected credentials (401, 403) or a rate limit (429) mean PayPal created nothing, so the operation returns to `AUTHORIZED` and can be tried again.
  - `DUPLICATE_INVOICE_NUMBER` means an earlier attempt did create the invoice, so the operation becomes `UNKNOWN` and is reconciled.
- **A timeout or 5xx** marks it `UNKNOWN`. The next action first searches PayPal for the operation's unique invoice number:
  - if found, ProofPay adopts that invoice
  - if not found, it is safe to create the invoice (with the same `PayPal-Request-Id`)

  An ambiguous create is never blindly repeated.
- **A send timeout** is checked by reading the invoice back.
- **In-flight states left by a crash** (more than 2 minutes old) are reconciled the same way.
- **Concurrent "Create & send" clicks** cannot both proceed: the state transition is atomic, and the second gets `OPERATION_IN_PROGRESS`.

### Status, cancel and webhooks

- **Status:** "Refresh status" reads the invoice from PayPal. `PAID` is shown only when PayPal reports it.
- **Checked on every answer:** whenever PayPal returns an invoice, its number, id, currency and total are compared with the authorized operation. A mismatch is refused with `PAYPAL_MISMATCH`, and the last known state is kept.
- **Which API:** each operation's history records where it was created: `PayPal Sandbox API api-m.sandbox.paypal.com`, or `LOCAL TEST SERVER … (not PayPal)` during development.
- **Cancel:**
  - an authorized operation is cancelled locally
  - a draft is deleted at PayPal
  - a sent invoice is cancelled at PayPal

  Each releases the reservation. Paid invoices cannot be cancelled.
- **Webhooks** (optional, `POST /api/paypal/webhook`):
  - Every event is verified with PayPal's verify-webhook-signature API using `PAYPAL_WEBHOOK_ID`. Unsigned or unverified events get 400 and change nothing.
  - Event ids are stored, so duplicates are ignored.
  - The event's own status is never trusted; the invoice is re-read from PayPal.
  - Webhooks need a public HTTPS URL, and its host added to `ALLOWED_HOSTS`. For local demos, use "Refresh status" (polling) instead.
- **Credentials:** read from `.env` into a `SecretStr`, used only inside the PayPal client, and never logged, stored or returned. Access tokens are cached in memory and renewed a minute before expiry, or once after a 401.
- **Configuration checks:** live PayPal hosts and non-Sandbox environments are refused. Missing credentials give a clear `PAYPAL_NOT_CONFIGURED` (503), and the operation stays `AUTHORIZED`; no mock response is ever substituted. A local `http://127.0.0.1` base URL is accepted only when set explicitly, and is labelled as a local test server.

## Phase 3: identities, frozen versions, bilateral approval

### Demo identities and sessions

This is a lightweight demo authentication scheme, not production authentication.

- **Project creation** creates two participants, a freelancer and a client, each with a persistent id and display name. It returns one access key per participant (`ppk_…`), **shown once**. Only the SHA-256 hash of each key is stored.
- **Signing in** (`POST /api/sessions` with an access key) returns a session token (`pps_…`) that expires after `SESSION_TTL_HOURS` (default 12). Only its SHA-256 hash is stored. Signing out revokes it.
- **Every project request** sends `Authorization: Bearer <token>`. The server derives the participant, project and role from the session. Roles and user ids sent by the browser are never trusted:
  - a message's author comes from the session
  - an approval's role comes from the session
  - the freelancer's session cannot post or approve as the client
- **Project isolation:** a session only sees its own project. Other projects answer 404.
- **In the browser:** each tab acts as the participant named in its URL (`#/projects/<id>/as/<participant>`). That lets you demo the freelancer in one tab and the client in another. Sessions are remembered in this browser's local storage.

Security limitations:
- Whoever holds an access key acts as that participant.
- In this demo, the person who creates a project sees both keys and is trusted to give the client key only to the client. One person holding both keys can approve as both parties; the server can only guarantee that each approval comes from a different participant identity, not from a different human.
- There are no passwords, no email verification and no account recovery. Sign-in is rate limited per client address (10 failures per 5 minutes); nothing else is.
- Session tokens live in browser storage, so a cross-site scripting bug could steal them. React escapes all rendered text, but there is no further hardening.
- **Projects created before Phase 3** get their two participants from the stored names, but no keys. Issue keys locally with the CLI (this also rotates keys and revokes sessions for any project):

  ```powershell
  cd backend
  .venv\Scripts\python -m app.cli list-projects
  .venv\Scripts\python -m app.cli issue-access-keys <project_id>
  ```

### Frozen versions

- **Freezing** ("Freeze draft…", `POST /versions` with `{"confirm": true}` and `If-Match: "<draft revision>"`) turns the saved draft into the next version, `v1`, `v2` and so on, sequential per project.
- **Freezing is refused when:**
  - any draft check fails (`DRAFT_INCOMPLETE`)
  - the revision is stale (409)
  - the terms equal the latest version (`VERSION_UNCHANGED`)
- **One transaction:** the revision check, snapshot, version number and hash are all done inside one `BEGIN IMMEDIATE` transaction, so concurrent freezes cannot create duplicate versions.
- **Append-only:** frozen versions are never edited or deleted. There is no API for it, and database triggers reject it. Editing the draft never changes a frozen version; "Start new draft from this version" copies a version's terms into the draft and leaves the version untouched.
- **Canonical snapshot** (schema `proofpay.agreement.v1`):
  - **Contents:** project id, version number, previous hash, the draft revision it came from, both participants, and the terms. The terms are title, scope, deliverables, currency, total, revision allowance, additional terms, and the milestones with their ids, positions, names, descriptions and amounts.
  - **Encoding:** JSON with sorted keys and no extra whitespace, UTF-8 encoded with non-ASCII characters kept as-is. Nulls are explicit. Lists keep their order. Money is canonical decimal strings; floats are rejected. There is no Unicode normalization and no timestamps.
  - **Hash:** `content_hash = SHA-256(canonical bytes)`.
  - **Not hashed:** approvals and creation time are stored separately.

### Bilateral approval

- **Who approves:** each version needs the freelancer's approval and the client's approval, each given by that participant's own session.
- **What is approved:** the request carries the hash the person was shown. The server compares it with the stored hash (`HASH_MISMATCH` otherwise) and records the approval against that exact version and hash.
- **Rules:**
  - Approvals are append-only (database triggers), with one per role and one per participant per version.
  - A second attempt gets `ALREADY_APPROVED`.
  - Only the latest version can be approved; older ones get `VERSION_SUPERSEDED`.
  - There is no withdrawal: changing terms requires a new version.
  - Approvals never carry over to a new version.
- **Version statuses:** `awaiting_approvals`, `partially_approved`, `fully_approved`, `superseded`. Superseded means a later version exists. For a fully approved version, it means a later version is also fully approved.
- **The authoritative agreement** is the latest fully approved version (`GET /agreement/approved`). A newly frozen v2 does not replace an approved v1 until both parties approve v2.

### Hash chain

Version 1's `previous_hash` is 64 zeros. Each later version's snapshot contains the previous version's hash. `GET /versions/verify` recomputes every hash and reports:
- missing versions
- altered snapshots
- changed previous-hash links
- duplicate hashes
- approvals that reference the wrong hash

The UI shows "chain verified", "chain invalid" with the problems, or "no versions yet".

This is a **tamper-evident hash chain stored in SQLite**: it detects changes, it does not prevent them. It is not a blockchain and not a legal signature.

## Phase 4: memory and evidence-grounded answers

Memory is conversation context. It never creates, freezes or approves agreement versions, never overrides the latest fully approved version, and cannot authorize anything. No code that decides about agreements reads memory.

- **Conversation history.**
  - **Authors:** human messages record their author (participant id and name) from the session.
  - **Assistant notes** have no participant and are never used as evidence of what a person said.
  - **Paging:** history is paginated (`?limit=&before=`) and the UI loads earlier messages on demand.
- **Memory extraction** ("Extract memories from conversation"):
  - **What the model returns:** a strict JSON schema. Malformed output, unknown categories or extra fields fail the whole request (`AI_INVALID_OUTPUT`) and nothing is saved.
  - **What the server checks** for each candidate:
    - every cited message exists in this project and was written by a person
    - the evidence quote appears word for word in a cited message
    - every number in the statement appears in the quote
    - approval, signature or payment wording is backed by the quote. For example, "might increase the budget to 650" cannot become "Approved budget: 650".
  - **Rejected candidates** are listed with reasons.
  - **Kept candidates** are stored as `candidate` with their source message ids, quotes, who said them, and whether they were stated or inferred.
- **Review.** Nothing becomes memory until a participant keeps it. Duplicates (same normalized statement) are marked `duplicate`. A newer memory can supersede an older one; the old one becomes `superseded` and is never rewritten. Statements are immutable at the database level, and every status change is logged in `memory_events` (memory history).
- **Retrieval.** Keyword ranking (BM25-style) over the project's own messages and active memories, done in Python. No vector database, embeddings or paid API is required. Semantic retrieval was not added; keyword search is the working implementation.
- **Ask ProofPay** (`POST /assistant/ask`):
  - **Questions about agreed terms** (approved, agreed, total, price, terms, milestones, version, payment…) are answered by **code from the database**; the AI model is not used. The answer gives the latest fully approved version, its total, milestones, hash and approval timestamps. If none exists, it is an explicit abstention: "No fully approved agreement exists…". Draft terms are labelled as not approved.
  - **Other questions** go to the model with a bounded set of retrieved evidence: up to 8 messages, up to 6 memories, the draft and versions. Then the server:
    - keeps only evidence references it actually provided, so they exist and belong to the project; fabricated ids are removed and listed
    - abstains when no valid evidence remains, when nothing relevant was found (the model is not called), or when AI is not configured
    - withholds answers that claim an approval with no approval record behind it
    - flags numbers that do not appear in the cited evidence
  - **Conflicts** between the conversation, the draft and the approved version are flagged. The approved version is named as authoritative.
  - **Stored answers:** answers are saved (`assistant_turns`). "Re-check evidence" re-reads every cited item from the database.
- These safeguards reduce hallucination risk; they do not eliminate it.

## Phase 2: agreement and workspace

**Identities (updated in Phase 3).** Phase 2 used a role toggle; Phase 3 replaced it with the demo identities described above. Messages are now posted as the signed-in participant.

What works:

- **Workspaces.** Create projects with a title, description, freelancer name and client name.
- **Persistent conversation.** Messages are stored in SQLite with an id, project id, role, author, content and timestamp, and returned in order. Empty messages are rejected. Only the backend itself writes `assistant` messages, so AI messages cannot be forged through the API.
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

`0003_identity_versions_approvals.sql` adds identities and agreement versions:

- `participants`, with two per project. Existing projects get theirs from the stored names, without access keys.
- `sessions`, which stores token hashes and expiry
- `messages.participant_id`, NULL for older messages and assistant notes, with a trigger that it matches the project and role
- `agreement_versions`, with a unique `(project_id, version_no)`, a unique hash, and triggers blocking update and delete
- `agreement_approvals`, with a unique `(version, role)` and `(version, participant)`, a trigger that the participant, role, project and hash all match, and triggers blocking update and delete

`0004_memory_assistant.sql` adds memory and the assistant:

- `memories`, whose content is immutable by trigger
- `memory_sources`, whose trigger requires human messages from the same project
- `memory_events`, which is append-only
- `assistant_turns`

`0005_gateway_invoices.sql` adds the gateway and PayPal records:

- `participants.billing_email`, set only by the participant
- `gateway_decisions`, append-only, with at most one ALLOW per idempotency key
- `invoice_operations`, whose authorized terms are immutable, which cannot be deleted, and whose state machine is described above
- `invoice_operation_events`, append-only
- `paypal_webhook_events`, holding processed event ids

Existing Phase 2 rows are not modified by 0003, 0004 or 0005. This was tested by upgrading a database created with the committed Phase 2 code (commit `4eac290`). Phase 7 adds no migration: the audit views read the existing tables.

`0006_braintree.sql` adds Braintree payments without changing existing rows:

- `invoice_operations.payment_provider`, `braintree_transaction_id`, `braintree_status` and `paid_at`
- `braintree_transactions`, an append-only record of every answer from Braintree

## Tech stack

Taken from `CONTEXT.md` section 10.

| Layer | Choice |
|---|---|
| Frontend | React 19 + Vite 6 (plain JavaScript) |
| Backend | Python 3.13, FastAPI, Pydantic, pydantic-settings, Uvicorn |
| Database | SQLite (Python standard library `sqlite3`) |
| AI | Local model via Ollama (implemented); a free hosted tier is allowed but not implemented |
| Payments | PayPal Sandbox Invoicing API v2; Braintree Sandbox (official `braintree` Python SDK) |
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
│   │   ├── cli.py            local admin: list projects, issue access keys
│   │   ├── host_guard.py     rejects non-local Host headers
│   │   ├── identity/         demo participants, access keys, sessions
│   │   ├── api/
│   │   │   ├── deps.py       DB connection, session -> actor, project membership, If-Match, AI provider
│   │   │   ├── routes/       thin route handlers (health, projects/sessions, messages, drafts, extraction, versions, memory)
│   │   │   └── schemas/      Pydantic request/response models
│   │   ├── config/           settings loaded from environment variables
│   │   ├── db/               connections, transactions, init_db(), helpers
│   │   │   └── migrations/   numbered .sql files applied in order at startup
│   │   ├── conversations/    projects (workspaces) and persistent messages
│   │   ├── agreements/
│   │   │   ├── drafts.py     editable drafts and milestones
│   │   │   ├── extraction/   AI proposal pipeline: schema, checks, service
│   │   │   ├── validation/   Decimal money rules and completeness checks
│   │   │   └── versions/     canonical snapshots, freezing, approvals, status, chain verification
│   │   ├── agents/
│   │   │   ├── providers.py  LLM provider abstraction (Ollama, none)
│   │   │   ├── assistant.py  evidence-grounded answers and abstention
│   │   │   └── prompts/      prompt templates for the AI components
│   │   ├── memory/           memory extraction checks, review, supersession, history
│   │   ├── retrieval/        keyword ranking and text helpers for evidence
│   │   ├── gateway/          Authorization Gateway: rules + decision log (service), reservations (ledger), PayPal executor
│   │   ├── audit/            timeline, decision audit and exports (read-only over existing records)
│   │   ├── paypal/           PayPal Sandbox config + REST client, imported only by the gateway
│   │   └── braintree_client/ Braintree Sandbox config + SDK wrapper, imported only by the gateway
│   └── tests/
│       ├── unit/             pure logic, configuration, import boundaries, PayPal client
│       ├── integration/      API-level tests (gateway rules, PayPal flow, audit, security, ...)
│       └── fake_paypal.py    in-memory PayPal API used by the tests (never a real call)
├── frontend/
│   ├── package.json
│   ├── vite.config.js        dev server on :5173, proxies /api to the backend
│   ├── index.html
│   ├── public/
│   └── src/
│       ├── api/              backend API calls (client with session token, projects, messages, drafts, versions, memory)
│       ├── hooks/            useBackendHealth, useAsync, useHashRoute
│       ├── lib/              sessions on this device, routes, version diff, formatting, draft-editor state
│       ├── components/       common/, projects/, workspace/, versions/, memory/, assistant/, payments/, audit/
│       └── pages/            HomePage (create, sign in, identities), WorkspacePage
├── docs/
│   ├── security-review.md    threat model, mitigations and known limitations
│   └── demo-script.md        3 to 5 minute presentation script
└── scripts/
    ├── demo_walkthrough.py   repeatable 17-step demo over the real API (stdlib only)
    ├── sandbox_verify.py     one-invoice verification against the real PayPal Sandbox
    └── braintree_sandbox_verify.py  one-transaction verification against the real Braintree Sandbox
```

Two boundaries are enforced by this layout and must stay that way:

- Only `backend/app/gateway/` may call `backend/app/paypal/`.
- `backend/app/memory/` and `backend/app/retrieval/` must never be imported by `backend/app/gateway/`.

## License

Not chosen yet. `CONTEXT.md` suggests an open-source license (for example MIT), and the hackathon requires one in the repo.

## Disclaimer

ProofPay is a hackathon prototype using PayPal Sandbox and fake data only. It does not hold funds, does not provide escrow, and does not create legally binding agreements. The agreement record is a tamper-evident hash chain, not an immutable ledger.
