"""Deterministic checks on AI proposals. Simple rules, not NLP.

What these checks do:
- Find *money mentions* in the people's messages: numbers written next to a
  currency (symbol, code or word), or after money words such as "total",
  "price", "budget", "for", "each". Numbers followed by units ("5 pages",
  "2 weeks", "10%"), dates, times, plain years, and shorthand such as "500k"
  are not money mentions.
- An AI amount is kept only if it equals a money mention. It is then labelled
  "matched", which means "this number was said as money somewhere"; it does NOT
  mean the amount belongs to that milestone or is the agreed price.
- Detect several different money amounts that could compete as the price, and
  amounts that appear after the proposed total (possible supersession).
- Find revision counts stated in the conversation ("two revisions",
  "revisions: 3").

What they cannot do: understand meaning. A person must review every value.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.agreements.validation.money import CURRENCY_DECIMALS

# Currency words. Ambiguous words map to several codes.
_CURRENCY_WORDS: dict[str, set[str]] = {code.lower(): {code} for code in CURRENCY_DECIMALS}
_CURRENCY_WORDS.update(
    {
        "dollar": {"USD", "CAD", "AUD", "NZD", "HKD", "SGD", "TWD"},
        "dollars": {"USD", "CAD", "AUD", "NZD", "HKD", "SGD", "TWD"},
        "euro": {"EUR"},
        "euros": {"EUR"},
        "pound": {"GBP"},
        "pounds": {"GBP"},
        "sterling": {"GBP"},
        "yen": {"JPY"},
        "yuan": {"CNY"},
        "rupees": set(),  # unsupported currency: blocks matching, never grounds
    }
)
_SYMBOLS: dict[str, set[str]] = {
    "$": {"USD", "CAD", "AUD", "NZD", "HKD", "SGD", "MXN", "TWD"},
    "€": {"EUR"},
    "£": {"GBP"},
    "¥": {"JPY", "CNY"},
}
# Codes that unambiguously name one currency (USD, "euros", ...).
_EXPLICIT = {w for w, codes in _CURRENCY_WORDS.items() if len(codes) == 1}

_UNIT_WORDS = {
    "page", "pages", "screen", "screens", "day", "days", "week", "weeks", "month", "months", "year", "years",
    "hour", "hours", "hr", "hrs", "minute", "minutes", "revision", "revisions", "round", "rounds", "item", "items",
    "percent", "%", "x", "times", "user", "users", "people", "word", "words", "image", "images", "logo", "logos",
    "section", "sections", "milestone", "milestones", "step", "steps", "phase", "phases", "version", "versions",
    "post", "posts", "video", "videos", "variant", "variants", "concept", "concepts", "am", "pm",
}
_SHORTHAND = {"k", "m", "mm", "bn", "b", "thousand", "million", "billion", "grand"}
_TOTAL_WORDS = {
    "total", "price", "budget", "cost", "costs", "quote", "quoted", "agreed", "agree", "overall", "fee", "sum",
    "altogether", "everything", "pay", "payment", "invoice", "charge",
}
_MONEY_CONTEXT = _TOTAL_WORDS | {
    "for", "each", "per", "milestone", "milestones", "deposit", "upfront", "rate", "amount", "paid", "balance",
    "remaining", "final", "installment", "instalment",
}
_PER_UNIT = {"each", "per", "apiece"}

_NUMBER_WORDS = {
    "zero": 0, "no": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}

_DATE_RE = re.compile(
    r"\b[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}\b|\b[0-9]{1,2}[/.-][0-9]{1,2}[/.-][0-9]{2,4}\b|\b[0-9]{1,2}:[0-9]{2}\b"
)
_TOKEN_RE = re.compile(r"[$€£¥%]|[A-Za-z]+|[0-9][0-9,]*(?:\.[0-9]+)?|[^\sA-Za-z0-9]")
_THOUSANDS_RE = re.compile(r"^[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?$")


@dataclass
class MoneyMention:
    value: Decimal
    message_id: int
    currencies: set[str] = field(default_factory=set)  # possible codes; empty = unknown
    explicit_currency: bool = False  # named unambiguously (code or word like "euros")
    total_like: bool = False  # near "total", "price", "budget", "agreed", ...
    per_unit: bool = False  # followed by "each" / "per"


@dataclass
class ConversationFacts:
    money: list[MoneyMention]
    shorthand: list[tuple[str, int]]  # ("500k", message id)
    revisions: list[tuple[int, int]]  # (count, message id)


def _tokens(text: str) -> list[tuple[str, int, int]]:
    cleaned = _DATE_RE.sub(lambda m: " " * len(m.group()), text)
    return [(m.group(), m.start(), m.end()) for m in _TOKEN_RE.finditer(cleaned)]


def _parse_number(raw: str) -> Decimal | None:
    if "," in raw:
        if not _THOUSANDS_RE.match(raw):
            return None  # "1.250,00" or "1,25": ambiguous, never matched
        raw = raw.replace(",", "")
    try:
        return Decimal(raw)
    except InvalidOperation:
        return None


def _currency_of(token: str) -> set[str] | None:
    if token in _SYMBOLS:
        return _SYMBOLS[token]
    return _CURRENCY_WORDS.get(token.lower())


def _scan_message(message_id: int, text: str, facts: ConversationFacts) -> None:
    toks = _tokens(text)
    for i, (tok, start, end) in enumerate(toks):
        if not tok[0].isdigit():
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        attached = nxt is not None and nxt[1] == end  # e.g. "500k", "5pages", "2nd"
        nxt_word = nxt[0].lower() if nxt else ""

        if attached and nxt_word in _SHORTHAND:
            facts.shorthand.append((tok + nxt[0], message_id))
            continue
        if nxt and not attached and nxt_word in {"k", "thousand", "million", "billion", "grand", "m", "bn"}:
            facts.shorthand.append((f"{tok} {nxt[0]}", message_id))
            continue
        value = _parse_number(tok)
        if value is None:
            continue

        # Currency directly before (skipping ':' / '-') or directly after.
        currencies: set[str] | None = None
        explicit = False
        j = i - 1
        while j >= 0 and toks[j][0] in (":", "-"):
            j -= 1
        if j >= 0 and (c := _currency_of(toks[j][0])) is not None:
            currencies, explicit = c, toks[j][0].lower() in _EXPLICIT
        elif nxt and (c := _currency_of(nxt[0])) is not None and not (attached and nxt[0].isalpha() and nxt_word not in _CURRENCY_WORDS):
            currencies, explicit = c, nxt_word in _EXPLICIT

        if attached and nxt[0].isalpha() and currencies is None:
            continue  # "2nd", "3x", "5pages"
        if currencies is None:
            following = [t[0].lower() for t in toks[i + 1 : i + 3] if t[0].isalpha() or t[0] == "%"]
            if any(w in _UNIT_WORDS for w in following):
                continue
            if value == value.to_integral_value() and 1900 <= value <= 2100:
                continue  # looks like a year
        window = [t[0].lower() for t in toks[max(0, i - 4) : i] if t[0].isalpha() or t[0] in _SYMBOLS]
        in_money_context = any(w in _MONEY_CONTEXT or _currency_of(w) is not None for w in window)
        if currencies is None and not in_money_context:
            continue  # a bare number with no money context
        after = [t[0].lower() for t in toks[i + 1 : i + 3] if t[0].isalpha()]
        facts.money.append(
            MoneyMention(
                value=value,
                message_id=message_id,
                currencies=set(currencies or ()),
                explicit_currency=explicit,
                total_like=any(w in _TOTAL_WORDS for w in window + after),
                per_unit=any(w in _PER_UNIT for w in after),
            )
        )


_REVISION_RES = [
    re.compile(r"\b([0-9]{1,3}|zero|no|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:free\s+|rounds?\s+of\s+|included\s+)?revisions?\b", re.I),
    re.compile(r"\brevisions?\s*(?:included)?\s*[:=]?\s*([0-9]{1,3}|one|two|three|four|five|six|seven|eight|nine|ten)\b", re.I),
]


def analyse(messages: list[tuple[int, str]]) -> ConversationFacts:
    """Scan (message id, content) pairs. Message ids are never part of the text."""
    facts = ConversationFacts(money=[], shorthand=[], revisions=[])
    for message_id, content in messages:
        _scan_message(message_id, content, facts)
        for regex in _REVISION_RES:
            for m in regex.finditer(content):
                word = m.group(1).lower()
                count = int(word) if word.isdigit() else _NUMBER_WORDS[word]
                facts.revisions.append((count, message_id))
    return facts


def money_sources(amount: Decimal, facts: ConversationFacts) -> list[int]:
    """Message ids where `amount` was written as money (empty = not found)."""
    return sorted({m.message_id for m in facts.money if m.value == amount})


def currency_evidence(code: str, facts: ConversationFacts) -> str:
    """'stated' if a money amount is written with this currency unambiguously,
    'symbol' if only an ambiguous symbol/word allows it, else 'absent'."""
    if any(m.explicit_currency and code in m.currencies for m in facts.money):
        return "stated"
    if any(code in m.currencies for m in facts.money):
        return "symbol"
    return "absent"


def competing_prices(
    facts: ConversationFacts, total: Decimal | None, total_sources: list[int], milestone_amounts: list[Decimal]
) -> tuple[list[MoneyMention], list[MoneyMention]]:
    """(competing, later) price candidates.

    Candidates are money mentions that look like a price (with a currency or a
    price word) and are not per-unit. Values that equal the proposed total or a
    proposed milestone amount are explained and ignored. `later` are competing
    values written after the last message that mentions the proposed total.
    """
    explained = set(milestone_amounts)
    if total is not None:
        explained.add(total)
    candidates = [m for m in facts.money if (m.currencies or m.total_like) and not m.per_unit]
    competing = [m for m in candidates if m.value not in explained]
    last_total_msg = max(total_sources) if total_sources else None
    later = [m for m in competing if last_total_msg is not None and m.message_id > last_total_msg]
    return competing, later
