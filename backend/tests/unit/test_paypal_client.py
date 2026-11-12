import json

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.paypal import config as paypal_config
from app.paypal.client import PayPalAPIError, PayPalClient, PayPalTimeout
from app.paypal.config import PayPalConfig
from tests.fake_paypal import BASE, FakePayPal


def settings(**overrides) -> Settings:
    base = {"_env_file": None, "paypal_client_id": "id", "paypal_client_secret": SecretStr("secret")}
    return Settings(**{**base, **overrides})


def test_configuration_validation():
    assert paypal_config.problem(settings()) is None
    assert "missing" in paypal_config.problem(settings(paypal_client_id=""))
    assert "missing" in paypal_config.problem(settings(paypal_client_id="your-sandbox-client-id"))
    assert "sandbox" in paypal_config.problem(settings(paypal_environment="live")).lower()
    assert paypal_config.problem(settings(paypal_base_url="https://api-m.paypal.com")) is not None  # live host refused
    assert paypal_config.problem(settings(paypal_base_url="http://api-m.sandbox.paypal.com")) is not None
    assert paypal_config.problem(settings(paypal_base_url="https://evil.example")) is not None
    assert paypal_config.problem(settings(paypal_base_url="http://127.0.0.1:9999")) is None
    with pytest.raises(paypal_config.PayPalConfigError):
        paypal_config.load(settings(paypal_client_secret=SecretStr("")))


def test_secrets_never_appear_in_reprs():
    s = settings(paypal_client_secret=SecretStr("super-secret-value"))
    assert "super-secret-value" not in repr(s) and "super-secret-value" not in str(s.model_dump())
    cfg = paypal_config.load(s)
    assert "super-secret-value" not in repr(cfg)


def make(fake=None, clock=None):
    fake = fake or FakePayPal()
    cfg = PayPalConfig(BASE, "test-client", "test-secret", 5, "WH-1", True)
    return PayPalClient(cfg, transport=fake, **({"clock": clock} if clock else {})), fake


def test_oauth_token_is_cached_and_renewed_before_expiry():
    now = [1000.0]
    client, fake = make(clock=lambda: now[0])
    client.get_invoice  # noqa: B018
    client.search_by_invoice_number("x")
    client.search_by_invoice_number("y")
    assert fake.tokens_issued == 1
    now[0] += 32400 - 30  # within the final minute of the token's life
    client.search_by_invoice_number("z")
    assert fake.tokens_issued == 2


def test_revoked_token_is_renewed_once():
    client, fake = make()
    client.search_by_invoice_number("a")
    fake.fail_next("POST", "/v2/invoicing/search-invoices", "401")
    client.search_by_invoice_number("b")
    assert fake.tokens_issued == 2


def test_bad_credentials_raise_clear_error():
    client, fake = make(FakePayPal(secret="other"))
    with pytest.raises(PayPalAPIError) as exc:
        client.search_by_invoice_number("a")
    assert "rejected the Sandbox credentials" in exc.value.message
    assert "test-secret" not in exc.value.message


def test_create_request_shape_and_idempotency_header():
    seen = {}
    fake = FakePayPal()

    def spy(method, url, headers, body, timeout):
        if url.endswith("/v2/invoicing/invoices") and method == "POST":
            seen.update(headers=headers, body=json.loads(body))
        return fake(method, url, headers, body, timeout)

    client, _ = make(spy)
    payload = {
        "detail": {"invoice_number": "PP-1", "currency_code": "USD"},
        "primary_recipients": [{"billing_info": {"email_address": "client@example.com"}}],
        "items": [{"name": "Design", "quantity": "1", "unit_amount": {"currency_code": "USD", "value": "250.00"}, "unit_of_measure": "AMOUNT"}],
    }
    invoice = client.create_invoice(payload, request_id="create-op1")
    assert invoice["id"] == "INV2-TEST-0001" and invoice["status"] == "DRAFT"
    assert seen["headers"]["Prefer"] == "return=representation"
    assert seen["headers"]["PayPal-Request-Id"] == "create-op1"
    assert seen["headers"]["Authorization"].startswith("Bearer ")
    assert seen["body"] == payload
    # Same request id: PayPal returns the same invoice instead of creating another.
    assert client.create_invoice(payload, request_id="create-op1")["id"] == "INV2-TEST-0001"
    assert len(fake.invoices) == 1


def test_timeouts_and_server_errors_are_ambiguous_client_errors_are_not():
    client, fake = make()
    fake.fail_next("GET", "/v2/invoicing/invoices/", "timeout_before")
    with pytest.raises(PayPalTimeout) as t:
        client.get_invoice("INV2-X")
    assert t.value.ambiguous
    fake.fail_next("POST", "/v2/invoicing/search-invoices", "500")
    with pytest.raises(PayPalAPIError) as e5:
        client.search_by_invoice_number("a")
    assert e5.value.ambiguous
    fake.fail_next("POST", "/v2/invoicing/search-invoices", "400")
    with pytest.raises(PayPalAPIError) as e4:
        client.search_by_invoice_number("a")
    assert not e4.value.ambiguous


def test_invoice_ids_are_path_safe():
    client, _ = make()
    with pytest.raises(PayPalAPIError):
        client.get_invoice("../../v1/oauth2/token")


def test_connection_check_reports_no_secrets():
    client, fake = make(FakePayPal())
    result = client.check_connection()
    assert result["authenticated"] is True and result["expires_in"] == 32400
    text = json.dumps(result)
    assert "A21-token" not in text and "test-secret" not in text and "test-client" not in text
    assert client.http_calls == len(fake.calls)


def test_rate_limit_is_a_definite_refusal():
    client, fake = make(FakePayPal())
    fake.fail_next("POST", "/v2/invoicing/invoices", "429")
    with pytest.raises(PayPalAPIError) as exc:
        client.create_invoice({"detail": {"invoice_number": "PP-1", "currency_code": "USD"}}, request_id="r1")
    assert exc.value.status == 429 and exc.value.name == "RATE_LIMIT_REACHED" and exc.value.ambiguous is False
