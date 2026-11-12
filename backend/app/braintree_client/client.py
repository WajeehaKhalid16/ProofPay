"""Thin wrapper around the official Braintree server SDK, Sandbox only.

Operations used:
  merchant_account.all()                       connectivity check and currency lookup
  transaction.sale({... submit_for_settlement}) charge a Sandbox test payment method
  transaction.find(id)                         read a transaction's current status
  transaction.search(order_id == ...)          find transactions of one operation (reconciliation)

This module only talks to Braintree. It never decides whether a payment is
allowed; app.gateway.braintree_executor is its only caller. It returns plain
dictionaries, so nothing outside this package depends on the SDK, and it never
returns or logs credentials or payment method nonces.
"""

from app.braintree_client.config import BraintreeConfig

# Braintree's published Sandbox test payment method nonces. No real card is involved.
TEST_NONCES = {
    "visa": "fake-valid-visa-nonce",
    "mastercard": "fake-valid-mastercard-nonce",
    "declined": "fake-processor-declined-visa-nonce",
}

# Statuses that mean Braintree accepted the charge.
SUCCESS_STATUSES = {"authorized", "submitted_for_settlement", "settling", "settlement_pending", "settlement_confirmed", "settled"}
# Statuses that mean no money moved, or the charge was undone.
DEAD_STATUSES = {"voided", "failed", "gateway_rejected", "processor_declined", "settlement_declined", "settlement_failed",
                 "authorization_expired"}


class BraintreeError(Exception):
    """`ambiguous` means the request may or may not have taken effect at Braintree."""

    def __init__(self, message: str, *, kind: str, ambiguous: bool):
        super().__init__(message)
        self.message = message
        self.kind = kind  # auth | rate_limit | timeout | network | server | invalid
        self.ambiguous = ambiguous


def _transaction_dict(t) -> dict:
    card = getattr(t, "credit_card_details", None)
    created = getattr(t, "created_at", None)
    return {
        "id": t.id,
        "status": str(t.status),
        "type": str(getattr(t, "type", "") or ""),
        "amount": str(t.amount) if t.amount is not None else None,
        "currency": getattr(t, "currency_iso_code", None),
        "merchant_account_id": getattr(t, "merchant_account_id", None),
        "order_id": getattr(t, "order_id", None),
        "processor_response_code": getattr(t, "processor_response_code", None),
        "processor_response_text": getattr(t, "processor_response_text", None),
        "card_type": getattr(card, "card_type", None) if card else None,
        "card_last4": getattr(card, "last_4", None) if card else None,
        "created_at": created.isoformat() + "Z" if created is not None else None,
    }


class BraintreeClient:
    def __init__(self, config: BraintreeConfig):
        import braintree  # the official SDK; imported only here

        self._bt = braintree
        self.config = config
        self._gateway = braintree.BraintreeGateway(
            braintree.Configuration(
                braintree.Environment.Sandbox,  # fixed: never Production
                merchant_id=config.merchant_id,
                public_key=config.public_key,
                private_key=config.private_key,
                timeout=config.timeout_seconds,
                wrap_http_exceptions=True,
            )
        )
        self.api_calls = 0  # requests made to Braintree by this process; not sensitive

    def _run(self, fn):
        ex = self._bt.exceptions
        self.api_calls += 1
        try:
            return fn()
        except (ex.AuthenticationError, ex.AuthorizationError) as exc:
            raise BraintreeError("Braintree rejected the Sandbox credentials.", kind="auth", ambiguous=False) from exc
        except ex.TooManyRequestsError as exc:
            raise BraintreeError("Braintree is rate limiting requests. Try again shortly.", kind="rate_limit", ambiguous=False) from exc
        except ex.UpgradeRequiredError as exc:
            raise BraintreeError("Braintree requires a newer SDK version.", kind="invalid", ambiguous=False) from exc
        except ex.NotFoundError:
            raise
        except (ex.http.TimeoutError, ex.GatewayTimeoutError, ex.RequestTimeoutError) as exc:
            raise BraintreeError("Braintree did not answer in time.", kind="timeout", ambiguous=True) from exc
        except ex.http.ConnectionError as exc:
            raise BraintreeError("Braintree could not be reached.", kind="network", ambiguous=True) from exc
        except Exception as exc:  # server errors and anything unexpected: outcome unknown
            raise BraintreeError(f"Braintree request failed ({type(exc).__name__}).", kind="server", ambiguous=True) from exc

    def merchant_accounts(self) -> list[dict]:
        def fetch():
            result = self._gateway.merchant_account.all()
            return [
                {"id": m.id, "currency": getattr(m, "currency_iso_code", None), "default": bool(getattr(m, "default", False)),
                 "status": getattr(m, "status", None)}
                for m in result.merchant_accounts
            ]

        return self._run(fetch)

    def sale(self, *, amount: str, order_id: str, test_card: str, merchant_account_id: str) -> dict:
        """Charge a Sandbox test payment method. Returns {"success", "transaction", "message"}."""
        nonce = TEST_NONCES[test_card]

        def run():
            return self._gateway.transaction.sale({
                "amount": amount,
                "order_id": order_id,
                "payment_method_nonce": nonce,
                "merchant_account_id": merchant_account_id,
                "options": {"submit_for_settlement": True},
            })

        result = self._run(run)
        transaction = getattr(result, "transaction", None)
        return {
            "success": bool(result.is_success),
            "transaction": _transaction_dict(transaction) if transaction is not None else None,
            "message": "" if result.is_success else str(getattr(result, "message", "") or "Braintree refused the payment."),
        }

    def find(self, transaction_id: str) -> dict | None:
        try:
            return _transaction_dict(self._run(lambda: self._gateway.transaction.find(transaction_id)))
        except self._bt.exceptions.NotFoundError:
            return None

    def search_by_order_id(self, order_id: str) -> list[dict]:
        def run():
            found = self._gateway.transaction.search(self._bt.TransactionSearch.order_id == order_id)
            return [_transaction_dict(t) for t in found.items]

        return self._run(run)
