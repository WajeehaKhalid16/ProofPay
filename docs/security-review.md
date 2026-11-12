# ProofPay security review (Phase 8)

Scope: the code on branch `phase-2/agreement-workspace` with the Phase 3 to 7 working-tree changes, reviewed in November 2026.

This is a hackathon prototype. The review lists what was checked, what protects each boundary, and what is **not** protected. It does not claim the system is secure in general.

## 1. What is being protected

| Asset | Why it matters |
|---|---|
| Payment authority | Only terms that both parties approved may lead to an invoice. |
| Agreement versions and approvals | They are the evidence of what was agreed. |
| Gateway decisions and invoice operations | They are the audit trail of every payment request. |
| PayPal Sandbox credentials | With them, anyone could create invoices as the configured account. |
| Access keys and session tokens | Each one acts as a participant. |

## 2. Trust boundaries

```
Browser (untrusted) ──HTTP──> FastAPI (HostGuard, CORS, auth) ──> services ──> SQLite
                                                   │
AI model (untrusted output) <── prompts ───────────┤
                                                   │
                     Authorization Gateway ──> executor ──> PayPal Sandbox (HTTPS)
```

- **Browser:** everything it sends is untrusted, including roles, amounts, hashes and decisions.
- **AI model:** its output is untrusted. It is parsed into strict schemas and re-checked by code.
- **Gateway and executor:** the gateway is the only authority, and the executor (`app/gateway/executor.py`) is the only code that calls PayPal.

## 3. Threats and mitigations

| # | Threat | Mitigation | Verified by |
|---|---|---|---|
| T1 | Acting as the other participant | The role, participant and project come from the session token. Role headers and body fields are ignored. Approvals need that participant's own session. | `test_security.py::test_frontend_cannot_choose_identity_by_header`, `test_identity.py` |
| T2 | Reading another project | Every project route uses the `project_actor` dependency. Other projects answer 404, not 403, so their existence is not revealed. | `test_identity.py::test_project_isolation_for_every_project_route`, `test_audit.py::test_audit_is_project_isolated_and_authenticated` |
| T3 | Guessing access keys | Keys are 256-bit random values. Only their SHA-256 hashes are stored. Sign-in is rate limited to 10 failures per client address per 5 minutes (429 `TOO_MANY_ATTEMPTS`), and a success resets the count. | `test_security.py::test_sign_in_brute_force_is_throttled`, `::test_successful_sign_in_resets_the_counter` |
| T4 | Theft of tokens from the database | Only SHA-256 hashes of keys and tokens are stored. Exports leave out every hash, key and token. | `test_audit.py::test_json_export_has_manifest_checksum_and_no_secrets` |
| T5 | An AI authorizing or sending payments | The Payment Agent's only tool is `request_invoice`, and its strict schema has no field for a decision. The gateway decides with deterministic rules. Sending needs an explicit freelancer action. Import-boundary tests keep `paypal` out of the agent code. | `test_gateway.py`, `test_payment_agent.py`, `unit/test_boundaries.py`; live HTTP run (forged "ALLOW" from the model → 502) |
| T6 | Prompt injection in the conversation | Conversation text is data. Agreement questions are answered from records. Memory and assistant output never reach the gateway. | `test_assistant.py`, `test_memory.py`, `unit/test_boundaries.py` |
| T7 | Tampering with amounts or decisions sent from the client | The request schema forbids extra fields such as `decision`, `version_no` and `content_hash`. JSON numbers are rejected for money. Every value is checked against the approved version. | `test_gateway.py` (schema and zero-amount tests) |
| T8 | Over-billing through races | The decision and its reservation are one `BEGIN IMMEDIATE` transaction. A partial unique index allows one ALLOW per idempotency key. An ambiguous PayPal result (`UNKNOWN`) keeps the reservation. | `test_concurrency.py`, `test_paypal_flow.py` |
| T9 | Duplicate PayPal invoices | Each operation has a unique `invoice_number` and `PayPal-Request-Id`. `UNKNOWN` is reconciled by searching PayPal before any retry. The state change is atomic, so double-clicks get `OPERATION_IN_PROGRESS`. | `test_paypal_flow.py`; live HTTP run against the local fake PayPal server |
| T10 | Rewriting history | Database triggers make versions, approvals, decisions, operation events and memory events append-only. The hash chain detects edited snapshots. | `test_versions.py::test_frozen_versions_cannot_be_edited_or_deleted`, `::test_approval_records_are_append_only`, `test_gateway.py::test_decisions_are_append_only`, `test_hash_chain.py` |
| T11 | SQL injection | All queries are parameterized. The only dynamic column names, in the executor's `_set`, come from a fixed allowlist (`_UPDATABLE`). | `test_security.py::test_sql_metacharacters_are_treated_as_data` |
| T12 | XSS from model output or PayPal data | React escapes all text, and nothing uses `dangerouslySetInnerHTML`. PayPal links are kept only if they are `https` URLs with a host and no quotes, angle brackets or whitespace (`safe_link`), and the UI renders only `https://` links. | `test_security.py::test_only_https_links_are_kept`, `::test_malicious_paypal_link_is_never_stored` |
| T13 | CSV formula injection in exports | Cells that start with `=`, `+`, `-`, `@`, a tab or a carriage return get a leading `'`. | `test_audit.py::test_csv_exports_and_formula_injection_is_neutralized` |
| T14 | DNS rebinding and cross-origin calls | HostGuard returns 400 `INVALID_HOST` for Host headers outside `ALLOWED_HOSTS`. CORS allows only the configured origins, without credentials. | `unit/test_startup.py::test_untrusted_host_headers_are_rejected` |
| T15 | Clickjacking, MIME sniffing and caching of API data | API responses carry `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`. | `test_security.py::test_api_security_headers` |
| T16 | Leaking PayPal credentials | The secret is a `SecretStr`, read only by `app/paypal`, and never logged, stored or returned. `/api/paypal/status` reports only whether it is configured. Nothing with a `VITE_` prefix holds a secret. | `unit/test_paypal_client.py`; repository secret scan |
| T17 | Using live PayPal | `PAYPAL_ENVIRONMENT` must be `sandbox`. Live hosts are refused, and a local `http://127.0.0.1` URL is accepted only when set explicitly. | `unit/test_paypal_client.py` |
| T18 | Forged webhooks | Missing signature headers get 400. Every event is verified by PayPal's verify-webhook-signature API. Event ids are stored so duplicates are ignored. The event's own status is never trusted: the invoice is re-read from PayPal. | `test_paypal_flow.py` (webhook tests) |
| T19 | Error messages leaking internals | One JSON error format, with no stack traces, SQL or paths. | `test_security.py::test_errors_never_leak_internals_or_secrets` |

## 4. Known limitations (not mitigated)

- **Demo authentication:**
  - Whoever holds an access key is that participant.
  - The project creator sees both keys, so one person can approve as both parties. The server guarantees separate identities, not separate humans.
  - There are no passwords, MFA, email verification or account recovery.
- **Tokens in localStorage:** session tokens live in browser storage, so a future XSS bug could steal them. There is no Content-Security-Policy header on the frontend dev server.
- **Rate limiting:**
  - It covers sign-in only, and is kept in memory per process, so it resets on restart and is not shared between workers.
  - The client address comes from the socket, so behind a proxy every request would share one address.
  - Other endpoints, including AI calls, are not rate limited.
- **Webhook replay window:** duplicate event ids are ignored and state is always re-read from PayPal, but `paypal-transmission-time` is not checked for freshness.
- **SQLite file:** anyone with file access can edit the database. The hash chain detects edited versions, but decisions and invoice records are protected only by triggers, which a person with direct file access can drop. This is tamper-evident at best, not tamper-proof.
- **No TLS:** the local servers use plain HTTP. A deployment would need HTTPS in front.
- **Exports are not signatures:** the SHA-256 in the manifest detects accidental changes. Anyone can recompute it after editing the file.
- **AI checks are heuristics:** they reduce, but do not eliminate, hallucinated terms and memories.
- **Real Sandbox not verified:** see the README section "Testing levels". The PayPal client was tested against mocks and a local fake server only.
- **Dependency audit:** dependencies are pinned, but no `pip-audit` or `npm audit` result is recorded in this review.

## 5. How this review was carried out

- **Code review** of the boundaries above.
- **Automated tests:** the backend pytest suite (test files above are under `backend/tests/integration/` unless marked `unit/`) and the frontend node tests.
- **Live HTTP run:**
  - the backend with a local fake PayPal HTTP server and a fake Ollama server
  - forged agent decisions, timeouts, duplicate submits, unsigned webhooks and cross-project access
- **Repository scans** for secrets and for files that should not be committed.
