"""Local administration commands (run on the machine that holds the database).

    .venv\\Scripts\\python -m app.cli list-projects
    .venv\\Scripts\\python -m app.cli issue-access-keys <project_id>

paypal-check makes one real authentication request to the configured PayPal API
(Sandbox only) and reports the result without printing any secret:

    .venv\\Scripts\\python -m app.cli paypal-check

braintree-check does the same for the Braintree Sandbox:

    .venv\\Scripts\\python -m app.cli braintree-check

issue-access-keys gives projects created before Phase 3 (which have no access
keys) a fresh freelancer key and client key, and rotates keys for any project.
Rotating revokes that project's open sessions. Keys are printed once and only
their hashes are stored.
"""

import sys

from app.config import get_settings
from app.db import get_connection, init_db
from app.identity.service import issue_access_keys


def paypal_check(settings) -> int:
    """Authenticate with the configured PayPal API using one real request. Prints no secrets."""
    from app.gateway.executor import check_connection

    result = check_connection(settings)
    if not result["configured"]:
        print("NOT CONFIGURED:", result["message"])
        return 1
    print("Target:        ", result["target"])
    if not result["authenticated"]:
        print("Authentication: FAILED", f"(HTTP {result.get('http_status')})", result["message"])
        return 1
    print("Authentication: OK (OAuth client-credentials token received; the token is not shown)")
    print("Token lifetime:", result.get("expires_in"), "seconds")
    print("App id:        ", result.get("app_id") or "not reported")
    scopes = result.get("scopes") or []
    invoicing = [s for s in scopes if "invoicing" in s]
    print("Invoicing scope:", "present" if invoicing else "NOT LISTED - enable Invoicing for the Sandbox app")
    account = result.get("account")
    if account:
        emails = ", ".join(_mask(e) for e in account.get("emails") or []) or "not reported"
        print("Account:       ", f"payer id {account.get('payer_id') or 'not reported'}; email {emails}")
    else:
        print("Account:       ", result.get("account_note") or "not reported")
    return 0


def braintree_check(settings) -> int:
    """Make one real request to the Braintree Sandbox. Prints no keys."""
    from types import SimpleNamespace

    from app.gateway import braintree_executor

    try:
        client = braintree_executor.client_for(SimpleNamespace(), settings)
    except braintree_executor.BraintreeUnavailableError as exc:
        print("NOT CONFIGURED:", exc.message)
        return 1
    result = braintree_executor.check_connection(client)
    print("Target:         Braintree Sandbox (production is never used)")
    if not result["authenticated"]:
        print("Authentication: FAILED.", result["message"])
        return 1
    print("Authentication: OK (the keys are not shown)")
    for account in result["merchant_accounts"]:
        print(f"Merchant account: {account['id']}  currency {account['currency']}{'  (default)' if account['default'] else ''}")
    if not result["merchant_accounts"]:
        print("Merchant accounts: none reported")
    return 0


def _mask(email: str) -> str:
    name, _, domain = str(email).partition("@")
    return f"{name[:2]}***@{domain}" if domain else "***"


def main(argv: list[str]) -> int:
    settings = get_settings()
    if argv[:1] == ["paypal-check"]:
        return paypal_check(settings)
    if argv[:1] == ["braintree-check"]:
        return braintree_check(settings)
    db_path = settings.resolved_database_path
    init_db(db_path)
    with get_connection(db_path) as conn:
        if argv[:1] == ["list-projects"]:
            for row in conn.execute("SELECT id, title FROM projects ORDER BY created_at"):
                print(f"{row['id']}  {row['title']}")
            return 0
        if len(argv) == 2 and argv[0] == "issue-access-keys":
            keys = issue_access_keys(conn, argv[1])
            print("New access keys (shown once; give each party only their own key):")
            for role, key in keys.items():
                print(f"  {role:<10} {key}")
            return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
