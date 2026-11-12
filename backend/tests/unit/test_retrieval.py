from app.retrieval.keyword import rank
from app.retrieval.text import normalized_key, quote_in, tokens


def test_tokens_drop_stopwords_and_stem():
    # Very short words are left unstemmed ("ins"); longer plurals are reduced ("fridays" -> "friday").
    assert tokens("What are the check-ins on Fridays?") == ["check", "ins", "friday"]


def test_rank_prefers_relevant_and_newer():
    docs = ["budget discussion 650", "colour palette navy", "budget again"]
    ranked = rank("budget", docs, lambda d: d, 5)
    assert [d for d, _ in ranked] == ["budget again", "budget discussion 650"]
    assert rank("zebra", docs, lambda d: d, 5) == []
    assert rank("", docs, lambda d: d, 5) == []


def test_quote_matching_is_exact_but_whitespace_and_case_tolerant():
    assert quote_in("We  might increase", "we might increase the budget")
    assert quote_in("“might increase”", "We might increase it")
    assert not quote_in("might double", "We might increase the budget")
    assert not quote_in("   ", "anything")


def test_normalized_key_for_duplicates():
    assert normalized_key("Weekly  check-ins on Fridays.") == normalized_key("weekly check ins on fridays")
