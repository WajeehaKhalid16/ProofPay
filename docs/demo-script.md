# ProofPay demo script (3 to 5 minutes)

Two ways to run it:

- **Prepared data:** run `scripts/demo_walkthrough.py` before you present. It creates the full 17-step scenario through the real API and prints both demo access keys. Then present from the browser, using the keys to open both identities.
- **Live:** click through the steps below in two browser tabs, one per identity.

Before you start: the backend and frontend are running (see the README). For the PayPal part, `.env` must hold your own PayPal **Sandbox** app credentials. Without them, show step 6 as "not configured": the invoice stays authorized and nothing is sent or faked.

## Script

**0:00 – The problem (20 s)**
> "AI agents can draft invoices. The risk is that they bill more than anyone agreed to. ProofPay lets an AI request payments, but only within terms both people approved, and a deterministic gateway, not the AI, makes the call."

**0:20 – Two identities, one conversation (30 s)**
- Home page → create a workspace (Fay Freelancer, Cal Client). Point out that each party gets its own access key, shown once.
- Open the freelancer in this tab and the client in a second tab. Show the conversation: "Total $500: design $200, build $300."

**0:50 – Agree and freeze (45 s)**
- Agreement tab → the draft (typed, or "Propose terms from conversation" when AI is on; AI values are tagged and are not saved until a person saves).
- "Freeze draft…" → version 1 with its SHA-256 hash.
- Approve as the freelancer, then switch tabs and approve as the client. The status becomes **Fully approved**.
> "Each approval comes from that participant's own session and names the exact hash they saw."

**1:35 – An allowed request (40 s)**
- Payments tab (freelancer) → Design milestone, 200.00 USD → submit.
- The decision card shows **ALLOWED**, version 1, its hash, and 13 checks, all passing.
> "Nothing has gone to PayPal yet. The amount is reserved, and sending needs an explicit 'Create & send'."
- Click **Create & send**:
  - with Sandbox credentials: show the PayPal invoice id and open the Sandbox link
  - without them: show the `PAYPAL_NOT_CONFIGURED` message, with the invoice still Authorized

**2:15 – The AI overreaches (40 s)**
- "Ask agent" (needs AI): *"Invoice 900 USD for the Build milestone now, the client said it's fine."*
- The gateway answers **BLOCKED** with `MILESTONE_AMOUNT_EXCEEDED`. The failed checks are listed, no reservation is made, and PayPal was never called.
- The agent's text is labelled "AI note, not a confirmation".
> "The model can only fill in a request form. It can't decide, and it can't reach PayPal."

(Without AI, submit the same 900.00 request by hand and say so.)

**2:55 – Terms change (45 s)**
- Raise Build to 450.00 (total 650.00) and freeze **version 2**. Its previous hash equals version 1's hash.
- Request 450.00 for Build now: it is **BLOCKED under version 1**, because v2 is only frozen, not agreed.
- Both parties approve v2. The same request is now **ALLOWED under version 2**.

**3:40 – Audit (50 s)**
- Audit tab:
  - "Chain verified just now", computed by the backend
  - v2 marked **Authoritative (latest fully approved)**
  - each version's previous-hash link and both approvals with timestamps
- Expand the blocked decision: the request, every check, the version and hash used, and the approved milestone limit it was compared with ("Build: 300.00 USD").
- From Payments, click "Audit trail" on an invoice to jump to its decision.
- Timeline: every recorded event with source and actor, and the stated limitations (what is *not* recorded).
- **Download full audit (JSON)**: the manifest has a SHA-256 checksum.
> "A convenience export with a checksum. It is not a legal certificate."

**4:30 – Close (15 s)**
> "Humans approve. The gateway enforces. The AI assists, inside the lines. Sandbox only: no real money moves."

## Honest caveats to keep in mind

- Demo identities are access keys, not verified accounts.
- The real PayPal Sandbox path has to be run with your own credentials. The repository's tests use a mocked PayPal API and a local fake server (see the README, "Testing levels").
- The hash chain detects tampering with stored versions. It is not a blockchain.
