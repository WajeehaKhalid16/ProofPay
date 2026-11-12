"""Braintree Sandbox configuration.

Only the Sandbox is supported: the environment is fixed in code, and any other
BRAINTREE_ENVIRONMENT value is refused, so ProofPay can never charge real money.
"""

from dataclasses import dataclass

from app.config import Settings


class BraintreeConfigError(ValueError):
    pass


@dataclass(frozen=True)
class BraintreeConfig:
    merchant_id: str
    public_key: str
    private_key: str  # kept only in memory; never logged or returned
    timeout_seconds: float

    def __repr__(self) -> str:  # never print the keys
        return "BraintreeConfig(environment='sandbox', merchant_id=***, public_key=***, private_key=***)"


def problem(settings: Settings) -> str | None:
    """Why Braintree cannot be used, or None if the configuration is usable."""
    if settings.braintree_environment.strip().lower() != "sandbox":
        return "Only BRAINTREE_ENVIRONMENT=sandbox is supported. ProofPay never uses production Braintree."
    values = (settings.braintree_merchant_id.strip(), settings.braintree_public_key.strip(),
              settings.braintree_private_key.get_secret_value().strip())
    if not all(values) or any(v.startswith("your-") for v in values):
        return ("Braintree Sandbox credentials are missing. Set BRAINTREE_MERCHANT_ID, BRAINTREE_PUBLIC_KEY "
                "and BRAINTREE_PRIVATE_KEY in .env.")
    return None


def load(settings: Settings) -> BraintreeConfig:
    issue = problem(settings)
    if issue:
        raise BraintreeConfigError(issue)
    return BraintreeConfig(
        merchant_id=settings.braintree_merchant_id.strip(),
        public_key=settings.braintree_public_key.strip(),
        private_key=settings.braintree_private_key.get_secret_value().strip(),
        timeout_seconds=settings.braintree_timeout_seconds,
    )
