"""Deterministic money handling. All values are Decimal; floats are never used.

Amounts travel through the API and database as canonical ASCII decimal strings
(for example "250.00"). Precision is never rounded away silently: an amount
with more decimal places than its currency allows is rejected on input, and is
displayed unrounded (and reported as an issue) if it is ever found in storage.
"""

import re
from decimal import Decimal, InvalidOperation

# Currencies supported by PayPal's REST APIs, with their minor-unit digits.
# Verify against PayPal's documentation before relying on a specific code.
CURRENCY_DECIMALS: dict[str, int] = {
    "AUD": 2, "BRL": 2, "CAD": 2, "CHF": 2, "CNY": 2, "CZK": 2, "DKK": 2,
    "EUR": 2, "GBP": 2, "HKD": 2, "HUF": 0, "ILS": 2, "JPY": 0, "MXN": 2,
    "MYR": 2, "NOK": 2, "NZD": 2, "PHP": 2, "PLN": 2, "SEK": 2, "SGD": 2,
    "THB": 2, "TWD": 0, "USD": 2,
}

DEFAULT_DECIMALS = 2
MAX_AMOUNT = Decimal("1000000000")  # sanity ceiling for a prototype
# ASCII digits only: Python's \d would also accept other scripts' digits.
_AMOUNT_RE = re.compile(r"^[0-9]{1,13}(\.[0-9]{1,4})?$")


class MoneyError(ValueError):
    """Raised when a currency code or amount is not acceptable."""


def normalize_currency(code: str | None) -> str | None:
    if code is None:
        return None
    value = code.strip().upper()
    if not value:
        return None
    if value not in CURRENCY_DECIMALS:
        raise MoneyError(f"Unsupported currency code '{code.strip()}'. Use a 3-letter code such as USD or EUR.")
    return value


def decimals_for(currency: str | None) -> int:
    return CURRENCY_DECIMALS.get(currency, DEFAULT_DECIMALS) if currency else DEFAULT_DECIMALS


def decimal_places(value: Decimal) -> int:
    exponent = value.normalize().as_tuple().exponent
    return -exponent if isinstance(exponent, int) and exponent < 0 else 0


def precision_ok(value: Decimal, currency: str | None) -> bool:
    return decimal_places(value) <= decimals_for(currency)


def parse_amount(raw: str | None, currency: str | None) -> Decimal | None:
    """Parse a decimal string into a positive Decimal valid for the currency."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if not _AMOUNT_RE.match(text):
        raise MoneyError(f"'{text}' is not a valid amount. Use digits 0-9 with an optional decimal point, for example 250.00.")
    try:
        value = Decimal(text)
    except InvalidOperation as exc:  # pragma: no cover - regex already guards this
        raise MoneyError(f"'{text}' is not a valid amount.") from exc
    if value <= 0:
        raise MoneyError("Amounts must be greater than zero.")
    if value > MAX_AMOUNT:
        raise MoneyError(f"Amounts must not exceed {MAX_AMOUNT}.")
    if not precision_ok(value, currency):
        label = currency or "this amount"
        raise MoneyError(f"{label} allows at most {decimals_for(currency)} decimal places; got '{text}'.")
    return value


def format_amount(value: Decimal | None, currency: str | None) -> str | None:
    """Canonical string for display and storage. Never rounds.

    If a value has more precision than the currency allows (which validation
    should make impossible), it is returned unrounded so the problem stays
    visible; check_terms reports it as AMOUNT_PRECISION_INVALID.
    """
    if value is None:
        return None
    if not precision_ok(value, currency):
        return format(value.normalize(), "f")
    quantum = Decimal(1).scaleb(-decimals_for(currency))
    return str(value.quantize(quantum))


def sum_amounts(values: list[Decimal]) -> Decimal:
    total = Decimal(0)
    for v in values:
        total += v
    return total
