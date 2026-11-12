"""Minimal PayPal REST client for the Sandbox Invoicing API v2 (standard library only).

Endpoints used (developer.paypal.com/docs/api/invoicing/v2/):
  POST   /v1/oauth2/token                                  client-credentials token
  POST   /v2/invoicing/invoices                            create draft invoice
  POST   /v2/invoicing/invoices/{id}/send                  send invoice
  GET    /v2/invoicing/invoices/{id}                       show invoice details
  POST   /v2/invoicing/invoices/{id}/cancel                cancel sent invoice (204)
  DELETE /v2/invoicing/invoices/{id}                       delete draft invoice (204)
  POST   /v2/invoicing/search-invoices                     search (by invoice_number)
  POST   /v1/notifications/verify-webhook-signature        webhook verification

This module makes HTTP calls only. It never decides whether an invoice is
allowed; app.gateway.executor is its only caller. Access tokens are cached in
memory and never logged, stored or returned.
"""

import base64
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from app.paypal.config import PayPalConfig

Transport = Callable[[str, str, dict, bytes | None, float], tuple[int, bytes]]


class PayPalError(Exception):
    """Base error. `ambiguous` means the request may or may not have taken effect."""

    ambiguous = False

    def __init__(self, message: str, *, status: int | None = None, name: str | None = None, debug_id: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.name = name
        self.debug_id = debug_id
        self.issues: list[str] = []


class PayPalTimeout(PayPalError):
    ambiguous = True


class PayPalNetworkError(PayPalError):
    ambiguous = True


class PayPalAPIError(PayPalError):
    """PayPal answered with an error. 5xx answers are treated as ambiguous."""

    @property
    def ambiguous(self) -> bool:  # type: ignore[override]
        return self.status is None or self.status >= 500


def urllib_transport(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read() or b""
    except (TimeoutError, socket.timeout) as exc:
        raise PayPalTimeout("PayPal did not answer in time.") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise PayPalTimeout("PayPal did not answer in time.") from exc
        raise PayPalNetworkError("PayPal could not be reached.") from exc


class PayPalClient:
    def __init__(self, config: PayPalConfig, transport: Transport | None = None, clock: Callable[[], float] = time.monotonic):
        self.config = config
        self._transport = transport or urllib_transport
        self._clock = clock
        self._lock = threading.Lock()
        self._token: str | None = None
        self._token_expires_at = 0.0
        self.token_requests = 0  # observable for tests; not sensitive
        self.http_calls = 0  # every HTTP request sent to PayPal by this process; not sensitive
        self.token_info: dict = {}  # non-secret facts about the last token: scopes, app id, lifetime

    # ---------------------------------------------------------------- auth

    def _access_token(self, force: bool = False) -> str:
        with self._lock:
            if not force and self._token and self._clock() < self._token_expires_at:
                return self._token
            basic = base64.b64encode(f"{self.config.client_id}:{self.config.client_secret}".encode()).decode()
            self.http_calls += 1
            status, raw = self._transport(
                "POST",
                f"{self.config.base_url}/v1/oauth2/token",
                {"Authorization": f"Basic {basic}", "Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"},
                b"grant_type=client_credentials",
                self.config.timeout_seconds,
            )
            data = _json(raw)
            if status != 200 or not isinstance(data, dict) or not data.get("access_token"):
                self._token = None
                raise PayPalAPIError(
                    "PayPal rejected the Sandbox credentials." if status in (400, 401) else f"PayPal token request failed (HTTP {status}).",
                    status=status, name=(data or {}).get("error") if isinstance(data, dict) else None,
                )
            self.token_requests += 1
            expires_in = float(data.get("expires_in") or 300)
            self._token = data["access_token"]
            self.token_info = {
                "expires_in": int(expires_in), "app_id": data.get("app_id"), "token_type": data.get("token_type"),
                "scopes": sorted(str(data.get("scope") or "").split()),
            }
            # Renew a minute early so a token never expires mid-request.
            self._token_expires_at = self._clock() + max(expires_in - 60, 30)
            return self._token

    def _call(self, method: str, path: str, body: dict | None = None, headers: dict | None = None) -> tuple[int, object]:
        for attempt in (0, 1):
            token = self._access_token(force=attempt == 1)
            h = {"Authorization": f"Bearer {token}", "Accept": "application/json", **(headers or {})}
            payload = None
            if body is not None:
                h["Content-Type"] = "application/json"
                payload = json.dumps(body).encode("utf-8")
            self.http_calls += 1
            status, raw = self._transport(method, f"{self.config.base_url}{path}", h, payload, self.config.timeout_seconds)
            if status == 401 and attempt == 0:
                continue  # token revoked or expired early: renew once
            data = _json(raw)
            if status >= 400:
                err = data if isinstance(data, dict) else {}
                details = err.get("details") or []
                detail = "; ".join(str(d.get("issue") or d.get("description") or "") for d in details if isinstance(d, dict))
                exc = PayPalAPIError(
                    f"PayPal error {status}: {err.get('name') or 'ERROR'}" + (f" ({detail})" if detail else "")
                    + (f": {err.get('message')}" if err.get("message") else ""),
                    status=status, name=err.get("name") or ("RATE_LIMIT_REACHED" if status == 429 else None),
                    debug_id=err.get("debug_id"),
                )
                exc.issues = [str(d.get("issue")) for d in details if isinstance(d, dict) and d.get("issue")]
                raise exc
            return status, data
        raise PayPalAPIError("PayPal rejected the access token.", status=401)  # pragma: no cover

    # ---------------------------------------------------------------- connection check

    def check_connection(self) -> dict:
        """Get a fresh token and, where PayPal allows it, the account behind the credentials.

        Returns only non-secret facts. Raises PayPalError if authentication fails.
        """
        self._access_token(force=True)
        result = {"authenticated": True, **self.token_info, "account": None, "account_note": ""}
        try:
            _, data = self._call("GET", "/v1/identity/oauth2/userinfo?schema=paypalv1")
            if isinstance(data, dict):
                result["account"] = {"payer_id": data.get("payer_id"), "user_id_present": bool(data.get("user_id")),
                                     "emails": [e.get("value") for e in data.get("emails") or [] if isinstance(e, dict)]}
        except PayPalError as exc:
            result["account_note"] = f"Account details not available for these credentials ({exc.message})."
        return result

    # ---------------------------------------------------------------- invoices

    def create_invoice(self, payload: dict, request_id: str) -> dict:
        _, data = self._call(
            "POST", "/v2/invoicing/invoices", payload,
            {"Prefer": "return=representation", "PayPal-Request-Id": request_id},
        )
        if isinstance(data, dict) and data.get("id"):
            return data
        # A minimal response is a link to the new invoice.
        href = data.get("href") if isinstance(data, dict) else None
        if href:
            return self.get_invoice(href.rstrip("/").rsplit("/", 1)[-1])
        raise PayPalAPIError("PayPal created an invoice but returned no invoice id.", status=None)

    def send_invoice(self, invoice_id: str, request_id: str) -> dict:
        _, data = self._call(
            "POST", f"/v2/invoicing/invoices/{_seg(invoice_id)}/send",
            {"send_to_invoicer": True, "send_to_recipient": True}, {"PayPal-Request-Id": request_id},
        )
        return data if isinstance(data, dict) else {}

    def get_invoice(self, invoice_id: str) -> dict:
        _, data = self._call("GET", f"/v2/invoicing/invoices/{_seg(invoice_id)}")
        return data if isinstance(data, dict) else {}

    def search_by_invoice_number(self, invoice_number: str) -> list[dict]:
        _, data = self._call("POST", "/v2/invoicing/search-invoices?page=1&page_size=10", {"invoice_number": invoice_number})
        items = data.get("items") if isinstance(data, dict) else None
        return [i for i in (items or []) if isinstance(i, dict)]

    def cancel_invoice(self, invoice_id: str) -> None:
        self._call("POST", f"/v2/invoicing/invoices/{_seg(invoice_id)}/cancel", {"send_to_invoicer": True, "send_to_recipient": True})

    def delete_draft(self, invoice_id: str) -> None:
        self._call("DELETE", f"/v2/invoicing/invoices/{_seg(invoice_id)}")

    # ---------------------------------------------------------------- webhooks

    def verify_webhook(self, headers: dict[str, str], event: dict) -> bool:
        if not self.config.webhook_id:
            return False
        body = {
            "auth_algo": headers.get("paypal-auth-algo", ""),
            "cert_url": headers.get("paypal-cert-url", ""),
            "transmission_id": headers.get("paypal-transmission-id", ""),
            "transmission_sig": headers.get("paypal-transmission-sig", ""),
            "transmission_time": headers.get("paypal-transmission-time", ""),
            "webhook_id": self.config.webhook_id,
            "webhook_event": event,
        }
        _, data = self._call("POST", "/v1/notifications/verify-webhook-signature", body)
        return isinstance(data, dict) and data.get("verification_status") == "SUCCESS"


def _json(raw: bytes):
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None


def _seg(value: str) -> str:
    """Path-safe invoice id (PayPal ids are like INV2-XXXX-XXXX)."""
    safe = "".join(ch for ch in value if ch.isalnum() or ch in "-_")
    if not safe or safe != value:
        raise PayPalAPIError("Invalid PayPal invoice id.", status=None)
    return safe


def safe_link(url) -> str | None:
    """Only plain https URLs are kept, so a link from an API response can never be
    a javascript:, data: or other scheme that would run in the browser."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    from urllib.parse import urlparse

    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.hostname or any(ch in url for ch in "\"'<> \n\r\t"):
        return None
    return url.strip()


def recipient_view_url(invoice: dict) -> str | None:
    meta = (invoice.get("detail") or {}).get("metadata") or {}
    return safe_link(meta.get("recipient_view_url"))


def payer_link(send_response: dict) -> str | None:
    href = safe_link(send_response.get("href"))
    if href:
        return href
    for link in send_response.get("links") or []:
        if isinstance(link, dict) and link.get("rel") in ("payer-view", "payer_view"):
            return safe_link(link.get("href"))
    return None
