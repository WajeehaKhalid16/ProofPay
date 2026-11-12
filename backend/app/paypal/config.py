"""PayPal Sandbox configuration.

Only the Sandbox is supported. Live PayPal hosts are refused, so ProofPay can
never move real money. A local http://127.0.0.1 or http://localhost base URL is
accepted only when set explicitly (used by tests and the local demo's fake
PayPal server); it is reported as such and never substituted silently.
"""

from dataclasses import dataclass
from urllib.parse import urlparse

from app.config import Settings

SANDBOX_HOSTS = {"api-m.sandbox.paypal.com", "api.sandbox.paypal.com"}
LOCAL_HOSTS = {"127.0.0.1", "localhost"}


class PayPalConfigError(ValueError):
    pass


@dataclass(frozen=True)
class PayPalConfig:
    base_url: str
    client_id: str
    client_secret: str  # kept only in memory; never logged or returned
    timeout_seconds: float
    webhook_id: str | None
    is_local_test_server: bool

    def __repr__(self) -> str:  # never print the secret
        return f"PayPalConfig(base_url={self.base_url!r}, client_id=***, client_secret=***)"


def problem(settings: Settings) -> str | None:
    """Why PayPal cannot be used, or None if the configuration is usable."""
    if settings.paypal_environment.strip().lower() != "sandbox":
        return "Only PAYPAL_ENVIRONMENT=sandbox is supported. ProofPay never uses live PayPal."
    parsed = urlparse(settings.paypal_base_url.strip())
    host = (parsed.hostname or "").lower()
    if host in SANDBOX_HOSTS:
        if parsed.scheme != "https":
            return "PAYPAL_BASE_URL must use https for the PayPal Sandbox."
    elif host in LOCAL_HOSTS:
        if parsed.scheme != "http":
            return "A local PayPal test server must use http://127.0.0.1 or http://localhost."
    else:
        return "PAYPAL_BASE_URL must be the PayPal Sandbox (https://api-m.sandbox.paypal.com) or a local test server."
    client_id = settings.paypal_client_id.strip()
    secret = settings.paypal_client_secret.get_secret_value().strip()
    if not client_id or not secret or client_id.startswith("your-") or secret.startswith("your-"):
        return "PayPal Sandbox credentials are missing. Set PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET in .env."
    return None


def load(settings: Settings) -> PayPalConfig:
    issue = problem(settings)
    if issue:
        raise PayPalConfigError(issue)
    host = (urlparse(settings.paypal_base_url.strip()).hostname or "").lower()
    return PayPalConfig(
        base_url=settings.paypal_base_url.strip().rstrip("/"),
        client_id=settings.paypal_client_id.strip(),
        client_secret=settings.paypal_client_secret.get_secret_value().strip(),
        timeout_seconds=settings.paypal_timeout_seconds,
        webhook_id=settings.paypal_webhook_id.strip() or None,
        is_local_test_server=host in LOCAL_HOSTS,
    )
