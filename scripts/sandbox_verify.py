"""Verify ProofPay against the REAL PayPal Sandbox, end to end, through ProofPay's own API.

Prerequisites:
  1. .env holds your PayPal Sandbox app credentials (see README, "PayPal Sandbox").
  2. `backend\\.venv\\Scripts\\python -m app.cli paypal-check` (run in backend\\) reports "Authentication: OK".
  3. The backend is running.

Run (PowerShell, repository root):

    backend\\.venv\\Scripts\\python scripts\\sandbox_verify.py --client-email <Sandbox PERSONAL account email>

What it does, with ONE invoice only:
  - creates a new project: one milestone "5 pages", 500.00 USD, approved by both parties
  - sends an over-limit request (700.00) -> the gateway must BLOCK it and PayPal must receive nothing
  - sends the in-range request (500.00) -> ALLOW; still nothing sent to PayPal
  - "Create & send" once -> PayPal creates and sends the invoice
  - tries "Create & send" again -> must be refused; no second invoice
  - reads the invoice back from PayPal and compares it with ProofPay's stored record
  - with --cancel, cancels the invoice at PayPal at the end

It refuses to run unless the backend says its target is the real PayPal Sandbox.
Use --dry-run-local to exercise the same steps against a local test server; the
result is then labelled as NOT a PayPal verification.

Nothing here is a mock: every value printed comes from ProofPay's API, which got
it from the configured PayPal API. No secret is read, printed or saved. The
results file masks the client email.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

TERMS = {
    "title": "Sandbox verification: five-page website",
    "scope": "Five responsive pages",
    "deliverables": ["Five pages"],
    "currency": "USD",
    "total_amount": "500.00",
    "milestones": [{"name": "5 pages", "description": "ProofPay Sandbox verification invoice (test only)", "amount": "500.00"}],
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


def mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}***@{domain}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://127.0.0.1:8000/api")
    ap.add_argument("--client-email", required=True, help="Email of your Sandbox PERSONAL (buyer) account")
    ap.add_argument("--cancel", action="store_true", help="Cancel the invoice at PayPal at the end")
    ap.add_argument("--dry-run-local", action="store_true", help="Allow a local test server (result is NOT a PayPal verification)")
    ap.add_argument("--out", default="sandbox-results")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    base = args.api.rstrip("/")
    results: dict = {"started_at": datetime.now(UTC).isoformat(timespec="seconds"), "checks": []}

    def check(name: str, ok: bool, detail: str = "") -> bool:
        results["checks"].append({"check": name, "passed": bool(ok), "detail": detail})
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
        return bool(ok)

    def paypal():
        return call(base, "GET", "/paypal/status")[1]

    try:
        status = paypal()
    except (urllib.error.URLError, OSError):
        print(f"The backend is not running at {base}. Start it first (see README).")
        return 2
    if not status["configured"]:
        print("PayPal is not configured:", status["message"])
        print("Put your Sandbox credentials in .env, restart the backend, and run `python -m app.cli paypal-check`.")
        return 2
    real = status.get("target") == "sandbox"
    if not real and not args.dry_run_local:
        print("The backend is NOT pointed at the real PayPal Sandbox:", status["message"])
        print("Set PAYPAL_BASE_URL=https://api-m.sandbox.paypal.com and restart, or pass --dry-run-local.")
        return 2
    results["target"] = status["target"]
    results["is_real_paypal_sandbox"] = real
    print("Target:", status["message"])
    if not real:
        print("*** DRY RUN AGAINST A LOCAL TEST SERVER. THIS IS NOT A PAYPAL SANDBOX VERIFICATION. ***")

    # --- Agreement approved by both parties
    s, created = call(base, "POST", "/projects", {"title": "Sandbox verification", "description": "Real PayPal Sandbox check",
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
    call(base, "PUT", "/session/billing-email", {"billing_email": args.client_email}, C)
    draft = call(base, "POST", f"{P}/draft", TERMS, F)[1]
    version = call(base, "POST", f"{P}/versions", {"confirm": True}, F, {"If-Match": f'"{draft["revision"]}"'})[1]
    for token in (F, C):
        call(base, "POST", f"{P}/versions/1/approvals", {"confirm": True, "content_hash": version["content_hash"]}, token)
    state = call(base, "GET", f"{P}/agreement/status", token=C)[1]["state"]
    milestone = version["snapshot"]["terms"]["milestones"][0]["milestone_id"]
    results.update({"project_id": pid, "agreement_version": 1, "agreement_hash": version["content_hash"],
                    "client_email": mask(args.client_email)})
    print("\nAgreement")
    check("version 1 approved by both parties", state == "fully_approved", f"hash {version['content_hash'][:16]}…")

    def request(amount, key):
        return call(base, "POST", f"{P}/payments/requests", {"milestone_id": milestone, "amount": amount, "currency": "USD",
                                                             "payee_participant_id": client_id, "idempotency_key": key}, F)[1]

    # --- Blocked request must not reach PayPal
    print("\nBlocked request (700.00 against an approved 500.00)")
    calls_before = paypal()["api_calls"]
    # Sent directly, not through the AI agent, so this script always makes the same requests.
    via = "direct request"
    block = request("700.00", "sandbox-verify-0001")
    results["blocked_request"] = {"via": via, "decision": block["decision"], "reason_code": block["reason_code"],
                                  "reason_codes": block["reason_codes"], "decision_id": block["id"]}
    check(f"gateway BLOCKED the request ({via})", block["decision"] == "BLOCK", block["reason_code"])
    check("no invoice operation was created for it", block.get("operation") is None)
    check("PayPal received no request for it", paypal()["api_calls"] == calls_before,
          f"PayPal API calls before {calls_before}, after {paypal()['api_calls']}")

    # --- Allowed request: authorization alone sends nothing
    print("\nAllowed request (500.00)")
    allow = request("500.00", "sandbox-verify-0002")
    if not check("gateway ALLOWED the request", allow["decision"] == "ALLOW", allow["reason_code"]):
        return finish(results, args, keys, 1)
    op = allow["operation"]
    check("authorization alone sent nothing to PayPal", paypal()["api_calls"] == calls_before and op["state"] == "AUTHORIZED",
          f"state {op['state']}")

    # --- Create & send, once
    print("\nCreate & send")
    s, sent = call(base, "POST", f"{P}/payments/invoices/{op['id']}/submit", {"confirm": True}, F)
    if s != 200:
        check("Create & send accepted", False, f"HTTP {s} {sent.get('error', {}).get('code')}: {sent.get('error', {}).get('message')}")
        return finish(results, args, keys, 1)
    results["invoice"] = {"operation_id": op["id"], "invoice_number": sent["invoice_number"], "paypal_invoice_id": sent["paypal_invoice_id"],
                          "state_after_send": sent["state"], "paypal_status_after_send": sent["paypal_status"],
                          "link": sent["recipient_view_url"], "error_code": sent["error_code"], "error_message": sent["error_message"]}
    ok = check("PayPal returned an invoice id", bool(sent["paypal_invoice_id"]), str(sent["paypal_invoice_id"]))
    check("invoice was sent", sent["state"] == "SENT", f"state {sent['state']}; {sent['error_code'] or ''} {sent['error_message'] or ''}".strip())
    if not ok:
        return finish(results, args, keys, 1)
    s, again = call(base, "POST", f"{P}/payments/invoices/{op['id']}/submit", {"confirm": True}, F)
    check("a second Create & send is refused", s == 409, f"HTTP {s}")
    dup = request("500.00", "sandbox-verify-0002")
    check("the same request key cannot authorize twice", dup["decision"] == "BLOCK" and dup["reason_code"] == "DUPLICATE_REQUEST", dup["reason_code"])

    # --- Read back from PayPal and compare
    print("\nStatus from PayPal")
    time.sleep(2)
    s, synced = call(base, "POST", f"{P}/payments/invoices/{op['id']}/refresh", None, C)
    if s == 200:
        results["invoice"].update({"paypal_status": synced["paypal_status"], "state": synced["state"], "last_synced_at": synced["last_synced_at"]})
        check("invoice retrieved from PayPal", bool(synced["last_synced_at"]), f"PayPal status {synced['paypal_status']} at {synced['last_synced_at']}")
        check("PayPal's invoice id, amount and currency match the approved milestone",
              synced["paypal_invoice_id"] == sent["paypal_invoice_id"] and synced["amount"] == "500.00" and synced["currency"] == "USD",
              f"{synced['amount']} {synced['currency']} (the backend rejects any mismatch with PAYPAL_MISMATCH)")
        check("invoice is not marked paid", synced["state"] != "PAID", f"state {synced['state']}")
    else:
        check("invoice retrieved from PayPal", False, f"HTTP {s} {synced.get('error', {}).get('message')}")
    invoices = call(base, "GET", f"{P}/payments/invoices", token=F)[1]["invoices"]
    with_id = [i for i in invoices if i["paypal_invoice_id"]]
    check("exactly one PayPal invoice exists for this project", len(with_id) == 1, f"{len(with_id)} invoice(s)")
    audit = call(base, "GET", f"{P}/audit/decisions/{allow['id']}", token=C)[1]
    results["audit"] = {"allow_decision_id": allow["id"], "api_target": audit["paypal"]["api_target"],
                        "status_source": audit["paypal"]["status_source"], "version_no": audit["version"]["version_no"],
                        "content_hash": audit["version"]["content_hash"]}
    check("audit trail records the API used and the agreement version", bool(audit["paypal"]["api_target"]) and audit["version"]["version_no"] == 1,
          audit["paypal"]["api_target"])
    results["paypal_api_calls_total"] = paypal()["api_calls"] - calls_before

    if args.cancel:
        print("\nCancel")
        s, cancelled = call(base, "POST", f"{P}/payments/invoices/{op['id']}/cancel", {"confirm": True}, F)
        results["invoice"]["cancelled"] = s == 200 and cancelled.get("state") == "CANCELLED"
        check("PayPal confirmed the cancellation", results["invoice"]["cancelled"], f"HTTP {s}")

    failed = [c for c in results["checks"] if not c["passed"]]
    return finish(results, args, keys, 1 if failed else 0)


def finish(results, args, keys, code):
    results["finished_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    results["all_checks_passed"] = code == 0
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    kind = "sandbox" if results.get("is_real_paypal_sandbox") else "LOCAL-DRY-RUN-not-paypal"
    path = out / f"{kind}-verification-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    passed = sum(1 for c in results["checks"] if c["passed"])
    print(f"\n{passed}/{len(results['checks'])} checks passed. Results saved to {path}")
    if results.get("is_real_paypal_sandbox"):
        inv = results.get("invoice", {})
        if inv.get("paypal_invoice_id"):
            print(f"Now confirm it in PayPal: sign in at https://www.sandbox.paypal.com with the BUSINESS account and look for")
            print(f"invoice number {inv.get('invoice_number')} (PayPal id {inv.get('paypal_invoice_id')}).")
    else:
        print("This was a dry run against a local test server. It is NOT evidence of a PayPal Sandbox integration.")
    print("To see it in ProofPay, sign in on the home page with these demo keys (local demo only):")
    print(f"  freelancer: {keys['freelancer']}")
    print(f"  client:     {keys['client']}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
