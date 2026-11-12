"""Opt-in test against a REAL local Ollama model. Skipped unless PROOFPAY_LIVE_OLLAMA=1.

    $env:PROOFPAY_LIVE_OLLAMA = "1"; .venv\\Scripts\\python -m pytest tests/live -q -s

It sends the reported "business website" conversation to the model named in
PROOFPAY_LIVE_MODEL (default qwen2.5:3b) and checks the reviewed proposal. A
small model is not perfectly repeatable, so this is a quality check to run by
hand, not part of the normal suite.
"""

import os
import time

import pytest

from app.agents.prompts.extraction import SYSTEM_PROMPT, build_user_prompt
from app.agents.providers import OllamaProvider
from app.agreements.extraction.checks import analyse
from app.agreements.extraction.schema import output_json_schema
from app.agreements.extraction.service import parse_model_output, review_proposal
from tests.integration.test_extraction_regression import CONVERSATION

pytestmark = pytest.mark.skipif(os.environ.get("PROOFPAY_LIVE_OLLAMA") != "1", reason="set PROOFPAY_LIVE_OLLAMA=1 to call a real model")


def test_real_model_extracts_the_explicit_terms():
    provider = OllamaProvider(os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434"),
                              os.environ.get("PROOFPAY_LIVE_MODEL", "qwen2.5:3b"), 300)
    transcript = "\n".join(f"[{i}] {role.title()}: {text}" for i, (role, text) in enumerate(CONVERSATION, start=1))
    started = time.perf_counter()
    raw_text = provider.generate_json(SYSTEM_PROMPT, build_user_prompt(transcript), output_json_schema())
    print(f"\nmodel answered in {time.perf_counter() - started:.1f}s: {raw_text}")

    texts = [text for _, text in CONVERSATION]
    proposal, issues = review_proposal(parse_model_output(raw_text), analyse(list(enumerate(texts, start=1))), texts)

    assert proposal.title and proposal.scope
    assert proposal.currency == "USD" and proposal.total_amount == "500.00"
    assert proposal.revision_allowance == 2
    named = " ".join(proposal.deliverables).lower()
    assert all(page in named for page in ("home", "about", "services", "contact", "blog")), proposal.deliverables
    assert proposal.additional_terms and "14 days" in proposal.additional_terms and "Payment:" in proposal.additional_terms
    assert proposal.milestones and proposal.milestones[0].amount == "500.00"
    assert not [i for i in issues if i.source == "model"], [i.message for i in issues if i.source == "model"]
