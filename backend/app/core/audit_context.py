"""Where a request comes from, for the audit log. Kept in a context variable, so that the code
that changes something does not have to pass the request along."""

from contextvars import ContextVar
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send

MAX_USER_AGENT = 200


@dataclass(frozen=True)
class AuditContext:
    ip: str | None = None
    user_agent: str | None = None


NO_CONTEXT = AuditContext()  # a job or a script, not a request

audit_context_ctx: ContextVar[AuditContext] = ContextVar("audit_context", default=NO_CONTEXT)


class AuditContextMiddleware:
    """Runs inside ClientIpMiddleware, which puts the visitor's real address into the scope."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        agent = dict(scope["headers"]).get(b"user-agent", b"").decode("latin-1")
        context = AuditContext(client[0] if client else None, agent[:MAX_USER_AGENT] or None)
        token = audit_context_ctx.set(context)
        try:
            await self.app(scope, receive, send)
        finally:
            audit_context_ctx.reset(token)
