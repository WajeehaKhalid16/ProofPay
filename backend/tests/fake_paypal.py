"""In-memory fake of the PayPal REST endpoints ProofPay uses (for tests only).

Plugged into PayPalClient as its HTTP transport, so the real client code
(auth headers, paths, payloads, error handling) is exercised. Supports failure
injection to test timeouts and ambiguous outcomes.
"""

import base64
import json
from urllib.parse import urlparse

from app.paypal.client import PayPalNetworkError, PayPalTimeout

BASE = "http://127.0.0.1:9999"


class FakePayPal:
    def __init__(self, client_id="test-client", secret="test-secret", webhook_verified=True):
        self.client_id, self.secret = client_id, secret
        self.invoices: dict[str, dict] = {}
        self.by_request_id: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        self.bodies: list[dict] = []
        self.tokens_issued = 0
        self.webhook_verified = webhook_verified
        # Failure injection: list of (method, path_prefix, kind) consumed in order.
        # kind: "timeout_before" (nothing happens), "timeout_after" (effect happens, reply lost),
        #       "500", "400", "401"
        self.failures: list[tuple[str, str, str]] = []
        self._n = 0

    def fail_next(self, method, path_prefix, kind):
        self.failures.append((method, path_prefix, kind))

    def count(self, method, path_prefix):
        return sum(1 for m, p in self.calls if m == method and p.startswith(path_prefix))

    # transport signature: (method, url, headers, body, timeout) -> (status, bytes)
    def __call__(self, method, url, headers, body, timeout):
        path = urlparse(url).path
        self.calls.append((method, path))
        data = json.loads(body) if body and headers.get("Content-Type") == "application/json" else None
        if data is not None:
            self.bodies.append(data)
        failure = next((f for f in self.failures if f[0] == method and path.startswith(f[1])), None)
        if failure:
            self.failures.remove(failure)
            kind = failure[2]
            if kind == "timeout_before":
                raise PayPalTimeout("PayPal did not answer in time.")
            if kind == "network":
                raise PayPalNetworkError("PayPal could not be reached.")
            if kind == "429":
                return 429, json.dumps({"name": "RATE_LIMIT_REACHED", "message": "Too many requests."}).encode()
            if kind in ("500", "400", "401"):
                return int(kind), json.dumps({"name": "INJECTED", "message": f"Injected {kind}", "debug_id": "dbg1"}).encode()
            if kind == "timeout_after":
                self._handle(method, path, headers, data)
                raise PayPalTimeout("PayPal did not answer in time.")
        return self._handle(method, path, headers, data)

    def _handle(self, method, path, headers, data):
        if path == "/v1/oauth2/token":
            expected = "Basic " + base64.b64encode(f"{self.client_id}:{self.secret}".encode()).decode()
            if headers.get("Authorization") != expected:
                return 401, json.dumps({"error": "invalid_client"}).encode()
            self.tokens_issued += 1
            return 200, json.dumps({"access_token": f"A21-token-{self.tokens_issued}", "token_type": "Bearer", "expires_in": 32400}).encode()
        if not str(headers.get("Authorization", "")).startswith("Bearer A21-token-"):
            return 401, b'{"name":"AUTHENTICATION_FAILURE"}'

        if method == "POST" and path == "/v2/invoicing/invoices":
            rid = headers.get("PayPal-Request-Id")
            if rid and rid in self.by_request_id:
                return 201, json.dumps(self.invoices[self.by_request_id[rid]]).encode()
            number = data["detail"]["invoice_number"]
            if any(i["detail"]["invoice_number"] == number for i in self.invoices.values()):
                return 422, json.dumps({"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": "DUPLICATE_INVOICE_NUMBER"}]}).encode()
            self._n += 1
            inv_id = f"INV2-TEST-{self._n:04d}"
            invoice = {
                "id": inv_id, "status": "DRAFT",
                "detail": {**data["detail"], "metadata": {"recipient_view_url": f"https://www.sandbox.paypal.com/invoice/p/#{inv_id}"}},
                "primary_recipients": data["primary_recipients"], "items": data["items"],
                "amount": {"currency_code": data["detail"]["currency_code"], "value": data["items"][0]["unit_amount"]["value"]},
            }
            self.invoices[inv_id] = invoice
            if rid:
                self.by_request_id[rid] = inv_id
            return 201, json.dumps(invoice).encode()

        if path.startswith("/v2/invoicing/invoices/"):
            parts = path.split("/")
            inv_id = parts[4]
            invoice = self.invoices.get(inv_id)
            if invoice is None:
                return 404, b'{"name":"RESOURCE_NOT_FOUND"}'
            action = parts[5] if len(parts) > 5 else None
            if method == "GET" and action is None:
                return 200, json.dumps(invoice).encode()
            if method == "DELETE" and action is None:
                if invoice["status"] != "DRAFT":
                    return 422, b'{"name":"UNPROCESSABLE_ENTITY"}'
                invoice["status"] = "CANCELLED"  # gone from PayPal's point of view
                return 204, b""
            if method == "POST" and action == "send":
                if invoice["status"] != "DRAFT":
                    return 422, b'{"name":"UNPROCESSABLE_ENTITY","details":[{"issue":"CANNOT_SEND_INVOICE"}]}'
                invoice["status"] = "SENT"
                return 200, json.dumps({"href": f"https://www.sandbox.paypal.com/invoice/p/#{inv_id}", "rel": "payer-view", "method": "GET"}).encode()
            if method == "POST" and action == "cancel":
                if invoice["status"] not in ("SENT", "UNPAID"):
                    return 422, b'{"name":"UNPROCESSABLE_ENTITY"}'
                invoice["status"] = "CANCELLED"
                return 204, b""

        if method == "POST" and path == "/v2/invoicing/search-invoices":
            items = [i for i in self.invoices.values() if i["detail"]["invoice_number"] == data.get("invoice_number")]
            return 200, json.dumps({"items": items, "total_items": len(items), "total_pages": 1}).encode()

        if method == "POST" and path == "/v1/notifications/verify-webhook-signature":
            return 200, json.dumps({"verification_status": "SUCCESS" if self.webhook_verified else "FAILURE"}).encode()
        return 404, b'{"name":"NOT_FOUND"}'

    # test helper: simulate the client paying in the Sandbox
    def mark_paid(self, inv_id):
        self.invoices[inv_id]["status"] = "PAID"
