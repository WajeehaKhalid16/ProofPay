"""Verify ProofPay against the REAL Braintree Sandbox, end to end, through ProofPay's own API.

This is NOT a mocked test. The automated tests (pytest) use a fake Braintree
client and never leave your machine; this script makes ProofPay's backend send
real requests to the Braintree Sandbox with your own Sandbox keys.

Prerequisites:
  1. .env holds BRAINTREE_MERCHANT_ID, BRAINTREE_PUBLIC_KEY, BRAINTREE_PRIVATE_KEY and
     BRAINTREE_ENVIRONMENT=sandbox (see README, "Braintree Sandbox").
  2. In backend\\:  .venv\\Scripts\\python -m app.cli braintree-check   reports "Authentication: OK".
  3. The backend is running (restart it after editing .env).

Run (PowerShell, repository root):

    backend\\.venv\\Scripts\\python scripts\\braintree_sandbox_verify.py

What it does, with ONE successful Sandbox transaction:
  - creates a new project: one milestone "5 pages", 500.00 USD, approved by both parties
  - sends an over-limit request (700.00) -> the gateway must BLOCK it; Braintree must receive nothing
  - sends the in-range request (500.00) -> ALLOW; still nothing sent to Braintree
  - with --decline-first, the client first tries Braintree's declined test card -> nothing is charged
  - the client confirms the payment -> Braintree charges its Sandbox test Visa for exactly 500.00
  - tries to pay again -> must be refused; no second transaction
  - reads the transaction back from Braintree and compares it with ProofPay's record

It refuses to run if the backend has no Braintree Sandbox keys or Braintree rejects them.
No key is read, printed or saved by this script. No real money moves.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

TERMS = {
    "title": "Braintree Sandbox verification: five-page website",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages"],
    "currency": "USD",
    "total_amount": "500.00",
    "milestones": [{"name": "5 pages", "description": "ProofPay Braintree Sandbox verification (test only)", "amount": "500.00"}],
}


def call(base, method, path, body=None, token=None, headers=None, timeout=150):
    req = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
            return r.status, json.loads(data) if data else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://127.0.0.1:8000/api")
    ap.add_argument("--decline-first", action="store_true", help="First try Braintree's declined test card (nothing is charged)")
    ap.add_argument("--out", default="sandbox-results")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    base = args.api.rstrip("/")
    results: dict = {"provider": "Braintree Sandbox", "started_at": datetime.now(UTC).isoformat(timespec="seconds"), "checks": []}

    def check(name: str, ok: bool, detail: str = "") -> bool:
        results["checks"].append({"check": name, "passed": bool(ok), "detail": detail})
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
        return bool(ok)

    def bt_calls() -> int:
        return call(base, "GET", "/braintree/status")[1]["api_calls"]

    try:
        s, status = call(base, "GET", "/braintree/status")
    except (urllib.error.URLError, OSError):
        print(f"The backend is not running at {base}. Start it first (see README).")
        return 2
    if s != 200:
        print("This backend has no Braintree support. Restart it so it runs the current code.")
        return 2
    if not status["configured"]:
        print("REFUSING TO RUN: Braintree Sandbox is not configured.")
        print(status["message"])
        print("Add the three BRAINTREE_ keys to .env, restart the backend, and run this again.")
        return 2

    # --- Agreement approved by both parties
    s, created = call(base, "POST", "/projects", {"title": "Braintree Sandbox verification", "description": "Real Braintree Sandbox check",
                                                  "freelancer_name": "Fay Freelancer", "client_name": "Cal Client"})
    if s != 201:
        print("Could not create a project:", created)
        return 1
    pid = created["project"]["id"]
    P = f"/projects/{pid}"
    keys = created["access_keys"]
    client_id = next(p["id"] for p in created["project"]["participants"] if p["role"] == "client")
    F = call(base, "POST", "/sessions", {"access_key": keys["freelancer"]})[1]["token"]
    C = call(base, "POST", "/sessions", {"access_key": keys["client"]})[1]["token"]

    print("Braintree Sandbox connection")
    s, conn = call(base, "GET", f"{P}/payments/braintree/check", token=C)
    if s != 200 or not conn.get("authenticated"):
        print("REFUSING TO RUN: Braintree did not accept the configured Sandbox keys.")
        print(conn.get("message") or conn)
        return 2
    results["merchant_accounts"] = conn["merchant_accounts"]
    check("real request to Braintree Sandbox authenticated", True, conn["message"])
    if not check("a USD merchant account exists", any(a["currency"] == "USD" for a in conn["merchant_accounts"]),
                 ", ".join(f"{a['id']} ({a['currency']})" for a in conn["merchant_accounts"])):
        return finish(results, args, keys, 1)

    call(base, "PUT", "/session/billing-email", {"billing_email": "client-sandbox@example.com"}, C)
    draft = call(base, "POST", f"{P}/draft", TERMS, F)[1]
    version = call(base, "POST", f"{P}/versions", {"confirm": True}, F, {"If-Match": f'"{draft["revision"]}"'})[1]
    for token in (F, C):
        call(base, "POST", f"{P}/versions/1/approvals", {"confirm": True, "content_hash": version["content_hash"]}, token)
    state = call(base, "GET", f"{P}/agreement/status", token=C)[1]["state"]
    milestone = version["snapshot"]["terms"]["milestones"][0]["milestone_id"]
    results.update({"project_id": pid, "agreement_version": 1, "agreement_hash": version["content_hash"]})
    print("\nAgreement")
    check("version 1 approved by both parties", state == "fully_approved", f"hash {version['content_hash'][:16]}…")

    def request(amount, key):
        return call(base, "POST", f"{P}/payments/requests", {"milestone_id": milestone, "amount": amount, "currency": "USD",
                                                             "payee_participant_id": client_id, "idempotency_key": key}, F)[1]

    print("\nBlocked request (700.00 against an approved 500.00)")
    before = bt_calls()
    block = request("700.00", "bt-verify-0001")
    results["blocked_request"] = {"decision": block["decision"], "reason_code": block["reason_code"], "decision_id": block["id"]}
    check("gateway BLOCKED the request", block["decision"] == "BLOCK", block["reason_code"])
    check("no payable operation exists for it", block.get("operation") is None)
    s, _ = call(base, "POST", f"{P}/payments/invoices/{block['id']}/braintree/pay", {"confirm": True}, C)
    check("trying to pay the blocked decision is impossible", s == 404, f"HTTP {s}")
    check("Braintree received no request for it", bt_calls() == before, f"Braintree calls before {before}, after {bt_calls()}")

    print("\nAllowed request (500.00)")
    allow = request("500.00", "bt-verify-0002")
    if not check("gateway ALLOWED the request", allow["decision"] == "ALLOW", allow["reason_code"]):
        return finish(results, args, keys, 1)
    op = allow["operation"]
    check("authorization alone sent nothing to Braintree", bt_calls() == before and op["state"] == "AUTHORIZED", f"state {op['state']}")
    s, wrong = call(base, "POST", f"{P}/payments/invoices/{op['id']}/braintree/pay", {"confirm": True}, F)
    check("the freelancer cannot pay on the client's behalf", s == 403, f"HTTP {s}")

    pay_path = f"{P}/payments/invoices/{op['id']}/braintree/pay"
    if args.decline_first:
        print("\nDeclined test card")
        s, declined = call(base, "POST", pay_path, {"confirm": True, "test_card": "declined"}, C)
        results["declined_attempt"] = {"state": declined.get("state"), "error_code": declined.get("error_code"), "error_message": declined.get("error_message")}
        check("Braintree declined it and nothing was charged", s == 200 and declined["state"] == "AUTHORIZED" and declined["error_code"] == "BRAINTREE_DECLINED",
              str(declined.get("error_message")))

    print("\nPayment (client confirms; Braintree Sandbox test Visa)")
    s, paid = call(base, "POST", pay_path, {"confirm": True, "test_card": "visa"}, C)
    if s != 200:
        check("payment request accepted", False, f"HTTP {s} {paid.get('error', {}).get('code')}: {paid.get('error', {}).get('message')}")
        return finish(results, args, keys, 1)
    results["transaction"] = {"operation_id": op["id"], "order_id": paid["invoice_number"], "braintree_transaction_id": paid["braintree_transaction_id"],
                              "status_after_sale": paid["braintree_status"], "state": paid["state"], "amount": paid["amount"], "currency": paid["currency"],
                              "paid_at": paid["paid_at"], "error_code": paid["error_code"], "error_message": paid["error_message"],
                              "authorized_by_decision": allow["id"]}
    ok = check("Braintree returned a transaction id", bool(paid["braintree_transaction_id"]), str(paid["braintree_transaction_id"]))
    check("ProofPay recorded the payment", paid["state"] == "PAID" and paid["payment_provider"] == "braintree",
          f"state {paid['state']}, Braintree status {paid['braintree_status']}; {paid['error_code'] or ''} {paid['error_message'] or ''}".strip())
    if not ok:
        return finish(results, args, keys, 1)
    s, again = call(base, "POST", pay_path, {"confirm": True}, C)
    check("a second payment is refused", s == 409, f"HTTP {s}")

    print("\nStatus from Braintree")
    s, synced = call(base, "POST", f"{P}/payments/invoices/{op['id']}/braintree/refresh", None, C)
    if s == 200:
        results["transaction"].update({"status": synced["braintree_status"], "last_synced_at": synced["last_synced_at"]})
        check("transaction retrieved from Braintree", bool(synced["last_synced_at"]), f"status {synced['braintree_status']} at {synced['last_synced_at']}")
        check("id, amount and currency match the authorization", synced["braintree_transaction_id"] == paid["braintree_transaction_id"]
              and synced["amount"] == "500.00" and synced["currency"] == "USD", "500.00 USD (the backend rejects any mismatch)")
    else:
        check("transaction retrieved from Braintree", False, f"HTTP {s} {synced.get('error', {}).get('message')}")
    audit = call(base, "GET", f"{P}/audit/decisions/{allow['id']}", token=C)[1]
    bt = audit.get("braintree") or {}
    sales = [a for a in bt.get("attempts", []) if a["kind"] == "sale" and a["success"]]
    results["audit"] = {"allow_decision_id": allow["id"], "version_no": audit["version"]["version_no"], "content_hash": audit["version"]["content_hash"],
                        "recorded_attempts": len(bt.get("attempts", []))}
    check("audit trail links the transaction to the ALLOW decision and agreement version",
          bt.get("transaction_id") == paid["braintree_transaction_id"] and audit["decision"]["decision"] == "ALLOW" and audit["version"]["version_no"] == 1,
          f"decision {allow['id'][:8]}…, version 1")
    check("exactly one successful Braintree sale is recorded", len(sales) == 1, f"{len(sales)} sale(s)")
    results["braintree_api_calls"] = bt_calls() - before

    failed = [c for c in results["checks"] if not c["passed"]]
    return finish(results, args, keys, 1 if failed else 0)


def finish(results, args, keys, code):
    results["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    results["all_checks_passed"] = code == 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"braintree-sandbox-verification-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    passed = sum(1 for c in results["checks"] if c["passed"])
    print(f"\n{passed}/{len(results['checks'])} checks passed. Results saved to {path}")
    txn = results.get("transaction", {})
    if txn.get("braintree_transaction_id"):
        print("Now confirm it in Braintree: sign in at https://sandbox.braintreegateway.com, open Transactions,")
        print(f"and search for transaction {txn['braintree_transaction_id']} (order id {txn['order_id']}).")
    print("To see it in ProofPay, sign in on the home page with these demo keys (local demo only):")
    print(f"  freelancer: {keys['freelancer']}")
    print(f"  client:     {keys['client']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
