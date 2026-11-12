"""Keyword relevance ranking (BM25-style) over small project corpora.

ProofPay projects hold at most a few thousand messages and memories, so ranking
in Python over rows already filtered by project is simple and fast enough, and
needs no extra index to keep in sync. Semantic (embedding) retrieval is not
used; this keeps the project free of extra services and paid APIs.
"""

import math
from collections import Counter
from collections.abc import Callable, Sequence
from typing import TypeVar

from app.retrieval.text import tokens

T = TypeVar("T")

K1 = 1.2
B = 0.75


def rank(query: str, items: Sequence[T], text_of: Callable[[T], str], limit: int) -> list[tuple[T, float]]:
    """Return up to `limit` (item, score) pairs with score > 0, best first.

    Ties keep the later item first (newer messages/memories are more relevant).
    """
    q_terms = set(tokens(query))
    if not q_terms or not items:
        return []
    docs = [Counter(tokens(text_of(item))) for item in items]
    n = len(docs)
    avg_len = sum(sum(d.values()) for d in docs) / n or 1.0
    df = {t: sum(1 for d in docs if t in d) for t in q_terms}
    scored = []
    for index, (item, doc) in enumerate(zip(items, docs)):
        length = sum(doc.values()) or 1
        score = 0.0
        for t in q_terms:
            tf = doc.get(t, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * (tf * (K1 + 1)) / (tf + K1 * (1 - B + B * length / avg_len))
        if score > 0:
            scored.append((score, index, item))
    scored.sort(key=lambda s: (-s[0], -s[1]))
    return [(item, round(score, 4)) for score, _, item in scored[:limit]]
