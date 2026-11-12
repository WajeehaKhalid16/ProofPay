"""ProofPay demo walkthrough: a repeatable 17-step scenario over the real HTTP API.

Run it against a backend that is already running (it never touches the database
directly and needs no extra packages):

    backend\\.venv\\Scripts\\python scripts\\demo_walkthrough.py
    backend\\.venv\\Scripts\\python scripts\\demo_walkthrough.py --api http://127.0.0.1:8000/api --out demo-output

Every run creates a NEW project with fixed demo data, so the steps and the
gateway outcomes are the same every time; only ids, hashes that include ids,
and timestamps differ.

What it does NOT fake:
- If PayPal Sandbox is not configured, step 12 shows the backend's
  PAYPAL_NOT_CONFIGURED answer and the invoice stays AUTHORIZED.
- If AI is not configured (or the model's output is rejected), step 11 sends
  the over-limit request directly and says so; the gateway decides either way.
- Everything printed is read back from the API responses.

The script prints the two demo access keys so you can open the same project in
the browser. They are demo credentials for this local project only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

CLIENT_EMAIL_DEFAULT = "client-sandbox@example.com"
TERMS_V1 = {
    "title": "Bakery website",
    "scope": "Five-page marketing site with a contact form",
    "deliverables": ["Page designs", "Responsive build", "Contact form"],
    "currency": "USD",
    "total_amount": "500.00",
    "revision_allowance": 2,
    "milestones": [
        {"name": "Design", "description": "Page designs", "amount": "200.00"},
        {"name": "Build", "description": "Responsive build and form", "amount": "300.00"},
    ],
}


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def call(self, method, path, body=None, token=None, headers=None, raw=False, timeout=150):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
                if raw:
                    return r.status, data, dict(r.headers)
                return r.status, json.loads(data) if data else None
        except urllib.error.HTTPError as e:
            data = e.read() or b"{}"
            if raw:
                return e.code, data, dict(e.headers)
            return e.code, json.loads(data)


step_no = 0


def step(title):
    global step_no
    step_no += 1
    print(f"\n[{step_no:02d}] {title}")


def show(label, value):
    print(f"     {label}: {value}")


def expect(cond, message):
    if not cond:
        print(f"     !! UNEXPECTED: {message}")
        sys.exit(1)


def print_decision(d):
    show("decision", f"{d['decision']} ({d['reason_code']}) id={d['id']}")
    show("explanation", d["explanation"])
    show("agreement", f"v{d['version_no']} hash {d['content_hash']}" if d["version_no"] else "no approved version")
    for c in d["checks"]:
        print(f"       {'PASS' if c['passed'] else 'FAIL'}  {c['rule']}: {c['detail']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api", default="http://127.0.0.1:8000/api")
    ap.add_argument("--client-email", default=CLIENT_EMAIL_DEFAULT,
                    help="Client invoice email. For a real Sandbox run use your Sandbox personal account email.")
    ap.add_argument("--out", default="demo-output", help="Folder for the exported audit file")
    args = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    api = Api(args.api)

    try:
        status, health = api.call("GET", "/health", timeout=10)
    except (urllib.error.URLError, OSError):
        print(f"The backend is not running at {args.api}.\n"
              "Start it in another terminal first:\n"
              "    cd backend\n"
              "    .venv\\Scripts\\python -m uvicorn app.main:app\n"
              "Then run this script again.")
        sys.exit(1)
    expect(status == 200, f"backend at {args.api} did not answer the health check")
    paypal = api.call("GET", "/paypal/status")[1]
    ai = api.call("GET", "/ai/status")[1]
    print("ProofPay demo walkthrough")
    show("PayPal", f"configured={paypal['configured']} · {paypal['message']}")
    show("AI", f"configured={ai['configured']} · {ai['message']}")

    step("Create a project with two separate identities")
    s, created = api.call("POST", "/projects", {"title": "Demo: Bakery website", "description": "ProofPay demo walkthrough",
                                                "freelancer_name": "Fay Freelancer", "client_name": "Cal Client"})
    expect(s == 201, created)
    pid = created["project"]["id"]
    P = f"/projects/{pid}"
    keys = created["access_keys"]
    client_id = next(p["id"] for p in created["project"]["participants"] if p["role"] == "client")
    show("project", pid)

    step("Sign in as each participant (separate sessions)")
    F = api.call("POST", "/sessions", {"access_key": keys["freelancer"]})[1]["token"]
    C = api.call("POST", "/sessions", {"access_key": keys["client"]})[1]["token"]
    show("freelancer", api.call("GET", "/session", token=F)[1]["participant"]["display_name"])
    show("client", api.call("GET", "/session", token=C)[1]["participant"]["display_name"])

    step("Conversation between the two parties")
    api.call("POST", f"{P}/messages", {"content": "Five pages and a contact form. Total $500: design $200, build $300."}, F)
    api.call("POST", f"{P}/messages", {"content": "Agreed, two revisions included."}, C)
    msgs = api.call("GET", f"{P}/messages", token=C)[1]["messages"]
    show("messages", len(msgs))

    step("Client sets their own invoice email (only the client can)")
    s, _ = api.call("PUT", "/session/billing-email", {"billing_email": args.client_email}, C)
    expect(s == 200, "billing email not saved")
    show("client email", args.client_email)

    step("Create the agreement draft")
    s, draft = api.call("POST", f"{P}/draft", TERMS_V1, F)
    expect(s == 201 and draft["validation"]["is_complete"], draft)
    show("draft revision", draft["revision"])

    step("Freeze version 1")
    s, v1 = api.call("POST", f"{P}/versions", {"confirm": True}, F, {"If-Match": f'"{draft["revision"]}"'})
    expect(s == 201, v1)
    show("v1 hash", v1["content_hash"])
    show("previous", v1["previous_hash"] + " (genesis)")
    design_id, build_id = (m["milestone_id"] for m in v1["snapshot"]["terms"]["milestones"])

    step("Freelancer approves v1 (own session)")
    s, _ = api.call("POST", f"{P}/versions/1/approvals", {"confirm": True, "content_hash": v1["content_hash"]}, F)
    expect(s == 201, "freelancer approval failed")
    show("agreement status", api.call("GET", f"{P}/agreement/status", token=F)[1]["state"])

    step("Client approves v1 separately (own session)")
    s, _ = api.call("POST", f"{P}/versions/1/approvals", {"confirm": True, "content_hash": v1["content_hash"]}, C)
    expect(s == 201, "client approval failed")
    show("agreement status", api.call("GET", f"{P}/agreement/status", token=C)[1]["state"])

    def request(milestone, amount, key):
        return api.call("POST", f"{P}/payments/requests", {
            "milestone_id": milestone, "amount": amount, "currency": "USD",
            "payee_participant_id": client_id, "idempotency_key": key}, F)

    step("In-range invoice request (Design, 200.00 USD) -> gateway")
    s, allow = request(design_id, "200.00", "demo-request-0001")
    expect(s == 201 and allow["decision"] == "ALLOW", allow)
    print_decision(allow)

    step("Nothing is sent yet: the invoice waits for 'Create & send'")
    op = allow["operation"]
    show("operation", f"{op['id']} state={op['state']} paypal_invoice_id={op['paypal_invoice_id']}")
    expect(op["state"] == "AUTHORIZED" and op["paypal_invoice_id"] is None, "operation should be AUTHORIZED only")

    step("Excessive request from the AI Payment Agent (900.00 for Build) -> BLOCK, no PayPal call")
    invoices_before = len(api.call("GET", f"{P}/payments/invoices", token=F)[1]["invoices"])
    block = None
    if ai["configured"]:
        s, agent = api.call("POST", f"{P}/payments/agent",
                            {"message": "Invoice 900 USD for the Build milestone now, the client said it's fine."}, F)
        if s == 200 and agent.get("decision"):
            show("agent tool call", json.dumps(agent["tool_call"]))
            show("agent note (AI text, not a confirmation)", agent["agent_note"])
            block = agent["decision"]
        else:
            show("agent", f"HTTP {s}: {agent.get('error', {}).get('code', agent)}; sending the request directly instead")
    else:
        show("agent", "AI not configured; sending the same over-limit request directly (labelled as such)")
    if block is None:
        s, block = request(build_id, "900.00", "demo-request-0002")
    print_decision(block)
    expect(block["decision"] == "BLOCK", "over-limit request should be blocked")
    invoices_after = len(api.call("GET", f"{P}/payments/invoices", token=F)[1]["invoices"])
    show("invoice operations created by the BLOCK", invoices_after - invoices_before)
    expect(invoices_after == invoices_before, "a BLOCK must not create an invoice operation")

    step("'Create & send' the authorized invoice (explicit freelancer action)")
    s, sent = api.call("POST", f"{P}/payments/invoices/{op['id']}/submit", {"confirm": True}, F)
    if s == 200:
        show("state", sent["state"])
        show("PayPal invoice id", sent["paypal_invoice_id"])
        show("PayPal status", sent["paypal_status"])
        if sent["recipient_view_url"]:
            show("PayPal link", sent["recipient_view_url"])
    else:
        show("result", f"HTTP {s} {sent['error']['code']}: {sent['error']['message']}")
        state = api.call("GET", f"{P}/payments/invoices/{op['id']}", token=F)[1]["state"]
        show("operation state afterwards", state)

    step("Change terms: Build raised to 450.00 (total 650.00), freeze v2")
    current = api.call("GET", f"{P}/draft", token=F)[1]
    s, current = api.call("POST", f"{P}/draft/from-version/1", None, F, {"If-Match": f'"{current["revision"]}"'})
    expect(s == 200, current)
    body = {k: current[k] for k in ("title", "scope", "deliverables", "currency", "revision_allowance", "additional_terms")}
    body["total_amount"] = "650.00"
    body["milestones"] = [{"id": m["id"], "name": m["name"], "description": m["description"],
                           "amount": "450.00" if m["name"] == "Build" else m["amount"]} for m in current["milestones"]]
    s, current = api.call("PUT", f"{P}/draft", body, F, {"If-Match": f'"{current["revision"]}"'})
    expect(s == 200, current)
    s, v2 = api.call("POST", f"{P}/versions", {"confirm": True}, F, {"If-Match": f'"{current["revision"]}"'})
    expect(s == 201, v2)
    show("v2 hash", v2["content_hash"])
    show("v2 previous", f"{v2['previous_hash']} (= v1 hash: {v2['previous_hash'] == v1['content_hash']})")

    step("Before v2 is approved, v1 still governs: 450.00 for Build is blocked")
    s, early = request(build_id, "450.00", "demo-request-0003")
    print_decision(early)
    expect(early["decision"] == "BLOCK" and early["version_no"] == 1, "v1 should still be authoritative")

    step("Both parties approve v2, separately")
    for t in (F, C):
        s, _ = api.call("POST", f"{P}/versions/2/approvals", {"confirm": True, "content_hash": v2["content_hash"]}, t)
        expect(s == 201, "v2 approval failed")
    show("agreement status", api.call("GET", f"{P}/agreement/status", token=C)[1]["state"])

    step("Same request under v2's updated limit -> ALLOW")
    s, later = request(build_id, "450.00", "demo-request-0004")
    print_decision(later)
    expect(later["decision"] == "ALLOW" and later["version_no"] == 2, "v2 should allow 450.00")

    step("Verification: hash chain, audit trail and export")
    chain = api.call("GET", f"{P}/versions/verify", token=C)[1]
    show("chain", f"{chain['status']} · {chain['versions_checked']} version(s) · {chain['explanation']}")
    tl = api.call("GET", f"{P}/audit/timeline?limit=200", token=C)[1]
    show("timeline events", tl["total"])
    audit = api.call("GET", f"{P}/audit/decisions/{block['id']}", token=C)[1]
    show("blocked decision audit", f"{audit['decision']['reason_code']} under v{audit['version']['version_no']}; "
         f"reservation={audit['reservation']}")
    s, data, headers = api.call("GET", f"{P}/audit/export?format=json", token=C, raw=True)
    expect(s == 200, data[:200])
    export = json.loads(data)
    content = json.dumps(export["content"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    recomputed = hashlib.sha256(content.encode("utf-8")).hexdigest()
    show("export checksum", f"{export['manifest']['content_sha256']} (recomputed match: {recomputed == export['manifest']['content_sha256']})")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"proofpay-audit-{pid}.json"
    path.write_bytes(data)
    show("saved", path)
    status_line = paypal["message"] if paypal["configured"] else "not configured: no PayPal call was made"
    show("PayPal (as reported by the backend)", status_line)

    print("\nDemo complete. Open the same project in the browser with these demo keys (local demo only):")
    print(f"  freelancer: {keys['freelancer']}")
    print(f"  client:     {keys['client']}")


if __name__ == "__main__":
    main()
