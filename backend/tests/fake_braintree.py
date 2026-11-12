"""In-memory stand-in for app.braintree_client.client.BraintreeClient (never a real Braintree call).

It mimics the documented Sandbox behaviour the executor relies on: test cards that
succeed or are declined, lookup by id, search by order id, and failure injection.
"""

from app.braintree_client.client import BraintreeError


class FakeBraintree:
    def __init__(self, currencies=("USD",)):
        self.accounts = [{"id": f"merchant_{c.lower()}", "currency": c, "default": i == 0, "status": "active"}
                         for i, c in enumerate(currencies)]
        self.transactions: dict[str, dict] = {}
        self.calls: list[str] = []
        self.failures: list[tuple[str, str]] = []  # (operation, kind) consumed in order
        self.override: dict = {}  # fields forced onto the next sale's transaction
        self._n = 0

    @property
    def api_calls(self) -> int:
        return len(self.calls)

    def fail_next(self, operation: str, kind: str) -> None:
        self.failures.append((operation, kind))

    def _enter(self, operation: str) -> str | None:
        self.calls.append(operation)
        failure = next((f for f in self.failures if f[0] == operation), None)
        if failure is None:
            return None
        self.failures.remove(failure)
        kind = failure[1]
        if kind == "auth":
            raise BraintreeError("Braintree rejected the Sandbox credentials.", kind="auth", ambiguous=False)
        if kind == "rate_limit":
            raise BraintreeError("Braintree is rate limiting requests. Try again shortly.", kind="rate_limit", ambiguous=False)
        if kind == "timeout_before":
            raise BraintreeError("Braintree did not answer in time.", kind="timeout", ambiguous=True)
        if kind == "network":
            raise BraintreeError("Braintree could not be reached.", kind="network", ambiguous=True)
        return kind  # "timeout_after": the effect happens, then the reply is lost

    def merchant_accounts(self) -> list[dict]:
        self._enter("merchant_accounts")
        return [dict(a) for a in self.accounts]

    def sale(self, *, amount: str, order_id: str, test_card: str, merchant_account_id: str) -> dict:
        kind = self._enter("sale")
        account = next(a for a in self.accounts if a["id"] == merchant_account_id)
        self._n += 1
        declined = test_card == "declined"
        txn = {
            "id": f"bt{self._n:06d}", "status": "processor_declined" if declined else "submitted_for_settlement",
            "type": "sale", "amount": amount, "currency": account["currency"], "merchant_account_id": merchant_account_id,
            "order_id": order_id, "processor_response_code": "2000" if declined else "1000",
            "processor_response_text": "Do Not Honor" if declined else "Approved",
            "card_type": "Visa" if test_card != "mastercard" else "MasterCard", "card_last4": "1881",
            "created_at": "2026-11-12T10:00:00Z", **self.override,
        }
        self.override = {}
        self.transactions[txn["id"]] = txn
        if kind == "timeout_after":
            raise BraintreeError("Braintree did not answer in time.", kind="timeout", ambiguous=True)
        return {"success": not declined, "transaction": dict(txn), "message": "" if not declined else "Do Not Honor"}

    def find(self, transaction_id: str) -> dict | None:
        self._enter("find")
        txn = self.transactions.get(transaction_id)
        return dict(txn) if txn else None

    def search_by_order_id(self, order_id: str) -> list[dict]:
        self._enter("search")
        return [dict(t) for t in self.transactions.values() if t["order_id"] == order_id]
