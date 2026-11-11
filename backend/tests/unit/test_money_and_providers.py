from decimal import Decimal

import pytest

from app.agents.providers import OllamaProvider, ProviderNotConfigured, ProviderUnavailable, build_provider
from app.agreements.extraction.checks import analyse, currency_evidence, money_sources
from app.agreements.validation import MoneyError, format_amount, normalize_currency, parse_amount
from app.config import Settings
from app.host_guard import host_without_port


def money(text: str) -> set[Decimal]:
    return {m.value for m in analyse([(1, text)]).money}


def test_parse_amount_is_decimal_and_strict():
    assert parse_amount("250.5", "USD") == Decimal("250.5")
    assert isinstance(parse_amount("1", "USD"), Decimal)
    assert parse_amount(None, "USD") is None
    assert parse_amount("  ", "USD") is None
    for bad in ("0", "0.00", "-1", "1,000", "1e3", "inf", "12.345"):
        with pytest.raises(MoneyError):
            parse_amount(bad, "USD")


def test_parse_amount_rejects_non_ascii_digits():
    for bad in ("٥٠٠", "５００", "५००"):  # Arabic-Indic, full-width, Devanagari
        with pytest.raises(MoneyError):
            parse_amount(bad, "USD")


def test_format_amount_uses_currency_minor_units():
    assert format_amount(Decimal("5"), "USD") == "5.00"
    assert format_amount(Decimal("5"), "JPY") == "5"
    assert format_amount(None, "USD") is None


def test_format_amount_never_rounds_excess_precision():
    # Previously quantize() turned 50.50 JPY into "50". It must stay visible.
    assert format_amount(Decimal("50.50"), "JPY") == "50.5"
    assert format_amount(Decimal("1.005"), "USD") == "1.005"


def test_currency_normalization():
    assert normalize_currency(" usd ") == "USD"
    assert normalize_currency("") is None
    with pytest.raises(MoneyError):
        normalize_currency("ABC")


def test_money_mentions_handle_separators_and_context():
    assert money("Pay $1,250.50 now, then 300.") == {Decimal("1250.50")}
    assert money("Total is 300 for the build.") == {Decimal("300")}
    assert money("Two milestones of 250 each.") == {Decimal("250")}


def test_non_money_numbers_are_not_mentions():
    assert money("We need 5 pages and 3 responsive screens.") == set()
    assert money("Delivery 2026-12-01 at 10:30, revisions 2.") == set()
    assert money("Done by 2027.") == set()
    assert money("Discount of 10% on the 2nd page.") == set()


def test_shorthand_is_recorded_not_matched():
    facts = analyse([(1, "Budget is 500k USD, maybe 1.2m later.")])
    assert facts.money == []
    assert [s for s, _ in facts.shorthand] == ["500k", "1.2m"]


def test_money_sources_report_message_ids():
    facts = analyse([(7, "Price 400 USD."), (9, "OK, 400 USD it is.")])
    assert money_sources(Decimal("400"), facts) == [7, 9]
    assert money_sources(Decimal("7"), facts) == []


def test_currency_evidence():
    assert currency_evidence("USD", analyse([(1, "500 USD total")])) == "stated"
    assert currency_evidence("EUR", analyse([(1, "500 euros")])) == "stated"
    assert currency_evidence("USD", analyse([(1, "$500")])) == "symbol"
    assert currency_evidence("GBP", analyse([(1, "$500")])) == "absent"
    # A currency code not written next to an amount is not evidence.
    assert currency_evidence("CAD", analyse([(1, "Send the CAD drawings; budget 300.")])) == "absent"


def test_revision_counts_are_found():
    facts = analyse([(1, "Two revisions included."), (2, "revisions: 3")])
    assert sorted(c for c, _ in facts.revisions) == [2, 3]


def test_host_without_port():
    assert host_without_port("localhost:5173") == "localhost"
    assert host_without_port("[::1]:8000") == "[::1]"
    assert host_without_port("127.0.0.1") == "127.0.0.1"


def test_build_provider_requires_configuration():
    with pytest.raises(ProviderNotConfigured):
        build_provider(Settings(_env_file=None, llm_provider="none"))
    with pytest.raises(ProviderNotConfigured):
        build_provider(Settings(_env_file=None, llm_provider="ollama", llm_model=""))
    with pytest.raises(ProviderNotConfigured):
        build_provider(Settings(_env_file=None, llm_provider="somecloud", llm_model="x"))
    provider = build_provider(Settings(_env_file=None, llm_provider="ollama", llm_model="llama3.2:3b"))
    assert isinstance(provider, OllamaProvider)


def test_ollama_unreachable_raises_provider_unavailable():
    # Port 9 (discard) on localhost: nothing listens there in a normal setup.
    provider = OllamaProvider("http://127.0.0.1:9", "m", timeout_seconds=2)
    with pytest.raises(ProviderUnavailable):
        provider.generate_json("s", "u", {})
