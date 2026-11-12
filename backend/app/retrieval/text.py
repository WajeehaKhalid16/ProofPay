"""Small, deterministic text helpers for retrieval and evidence checks."""

import re
import unicodedata

_WORD_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)?")
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})

STOPWORDS = {
    "a", "an", "the", "and", "or", "but", "of", "to", "in", "on", "at", "for", "with", "by", "from", "is", "are",
    "was", "were", "be", "been", "it", "this", "that", "these", "those", "i", "you", "we", "they", "he", "she",
    "my", "your", "our", "their", "me", "us", "them", "do", "does", "did", "what", "which", "who", "whom", "how",
    "when", "where", "why", "can", "could", "would", "should", "will", "shall", "about", "any", "some", "there",
    "have", "has", "had", "not", "no", "so", "if", "as", "than", "then", "also", "just", "please", "tell", "say",
    "said",
}


def normalize(text: str) -> str:
    """Lowercase, NFKC, unify quotes, collapse whitespace. Used for comparisons only."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).lower()
    return " ".join(text.split())


def normalized_key(statement: str) -> str:
    """Key for duplicate detection: words only, order kept."""
    return " ".join(_WORD_RE.findall(normalize(statement)))


def tokens(text: str) -> list[str]:
    words = _WORD_RE.findall(normalize(text))
    out = []
    for w in words:
        if w in STOPWORDS or len(w) < 2 and not w.isdigit():
            continue
        # crude stemming: plural / -ing / -ed, enough for keyword matching
        for suffix in ("ing", "ed", "es", "s"):
            if len(w) > len(suffix) + 2 and w.endswith(suffix) and not w[0].isdigit():
                w = w[: -len(suffix)]
                break
        out.append(w)
    return out


def quote_in(quote: str, text: str) -> bool:
    """True if the (normalized) quote appears verbatim in the (normalized) text."""
    q = normalize(quote).strip(" \"'.")
    return bool(q) and q in normalize(text)
