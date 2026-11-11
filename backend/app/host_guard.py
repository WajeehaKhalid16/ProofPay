"""Reject requests whose Host header is not an allowed local host.

Guards against DNS rebinding: without this, a malicious website could resolve
its own hostname to 127.0.0.1 and use the visitor's browser to read or change
local ProofPay data (there is no authentication in this prototype).
Responses use the standard ProofPay JSON error format.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def host_without_port(host: str) -> str:
    host = host.strip().lower()
    if host.startswith("["):  # [::1]:8000
        end = host.find("]")
        return host[: end + 1] if end != -1 else host
    return host.split(":", 1)[0]


class HostGuardMiddleware:
    def __init__(self, app: ASGIApp, allowed_hosts: list[str]):
        self.app = app
        self.allowed = {h.strip().lower() for h in allowed_hosts}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket"):
            headers = dict(scope.get("headers") or [])
            host = host_without_port(headers.get(b"host", b"").decode("latin-1"))
            if host not in self.allowed:
                response = JSONResponse(
                    status_code=400,
                    content={"error": {"code": "INVALID_HOST", "message": "Invalid Host header.", "fields": []}},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)
