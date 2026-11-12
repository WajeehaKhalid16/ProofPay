"""Architecture boundaries that keep payment authority in one place.

- Only app.gateway may import app.paypal (the PayPal client).
- AI code (app.agents), memory and retrieval never import app.paypal or the executor.
- The gateway never imports memory, retrieval, AI providers, drafts' AI code or the assistant.
- The frontend never references PayPal credentials or PayPal's API.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "app"
FRONTEND = Path(__file__).resolve().parents[3] / "frontend" / "src"


def imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
            found |= {f"{node.module}.{a.name}" for a in node.names}
    return found


def modules_under(folder: str):
    return [p for p in (APP / folder).rglob("*.py")]


def test_only_the_gateway_imports_paypal():
    offenders = [
        str(p.relative_to(APP)) for p in APP.rglob("*.py")
        if not str(p.relative_to(APP)).startswith(("gateway", "paypal"))
        and any(m == "app.paypal" or m.startswith("app.paypal.") for m in imports(p))
    ]
    assert offenders == []


def test_ai_memory_and_retrieval_cannot_reach_paypal_or_the_executor():
    for folder in ("agents", "memory", "retrieval"):
        for p in modules_under(folder):
            mods = imports(p)
            assert not any(m.startswith("app.paypal") for m in mods), p
            assert not any(m.startswith("app.gateway.executor") or m == "app.gateway.executor" for m in mods), p


def test_payment_agent_only_uses_the_gateway_request_tool():
    mods = imports(APP / "agents" / "payment_agent.py")
    assert "app.gateway.service" in mods or "app.gateway.service" in {m.rsplit(".", 1)[0] for m in mods} or "app.gateway" in mods
    assert not any(m.startswith(("app.agreements.drafts", "app.agreements.versions", "app.memory")) for m in mods)


def test_gateway_does_not_read_ai_memory_drafts_or_conversation():
    for p in modules_under("gateway"):
        mods = imports(p)
        for forbidden in ("app.memory", "app.retrieval", "app.agents", "app.agreements.drafts", "app.agreements.extraction",
                          "app.conversations.messages"):
            assert not any(m == forbidden or m.startswith(forbidden + ".") for m in mods), (p, forbidden)


def test_frontend_never_handles_paypal_credentials_or_api():
    text = "\n".join(p.read_text(encoding="utf-8") for p in FRONTEND.rglob("*.js*"))
    for needle in ("PAYPAL_CLIENT", "client_secret", "api-m.sandbox.paypal.com", "/v2/invoicing", "oauth2/token"):
        assert needle not in text, needle


def test_only_the_gateway_reaches_braintree():
    # The Braintree SDK is imported only by app.braintree_client, and that package only by the gateway.
    sdk_users = [str(p.relative_to(APP)) for p in APP.rglob("*.py")
                 if any(m == "braintree" or m.startswith("braintree.") for m in imports(p))]
    assert all(u.startswith("braintree_client") for u in sdk_users), sdk_users
    offenders = [
        str(p.relative_to(APP)) for p in APP.rglob("*.py")
        if not str(p.relative_to(APP)).startswith(("gateway", "braintree_client"))
        and any(m.startswith("app.braintree_client") or m == "app.gateway.braintree_executor"
                or m == "app.gateway.braintree_executor" for m in imports(p))
        and not str(p.relative_to(APP)).replace("\\", "/").startswith(("api/routes/payments.py", "api/deps.py", "audit/", "cli.py"))
    ]
    assert offenders == []
    for folder in ("agents", "memory", "retrieval", "conversations", "agreements"):
        for p in modules_under(folder):
            assert not any("braintree" in m for m in imports(p)), p
