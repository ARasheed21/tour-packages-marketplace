import re
from ipaddress import ip_address

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response

DEFAULT_MAX_BODY = 1_048_576  # 1 MB for JSON
IMAGE_MAX_BODY = 5 * 1_048_576 + 65_536  # a 5 MB image plus multipart overhead
_IMAGE_UPLOAD_PATH = re.compile(r"^/api/v1/provider/tours/[^/]+/images$")


def _limit_for(path: str) -> int:
    return IMAGE_MAX_BODY if _IMAGE_UPLOAD_PATH.match(path) else DEFAULT_MAX_BODY


class BodySizeLimitMiddleware:
    """Reject request bodies over the limit with 413, using Content-Length or streamed bytes."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = _limit_for(scope["path"])
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and length.isdigit() and int(length) > limit:
            await self._reject(scope, receive, send)
            return

        if length is not None:
            await self.app(scope, receive, send)
            return

        # No Content-Length (chunked): buffer up to the limit, then replay to the app.
        chunks: list[Message] = []
        received = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                chunks.append(message)
                break
            received += len(message.get("body", b""))
            if received > limit:
                await self._reject(scope, receive, send)
                return
            chunks.append(message)
            if not message.get("more_body", False):
                break

        async def replay() -> Message:
            return chunks.pop(0) if chunks else await receive()

        await self.app(scope, replay, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(413, "PAYLOAD_TOO_LARGE", "The request body is too large.")
        await response(scope, receive, send)


class ClientIpMiddleware:
    """Take the visitor's address from the header the hosting proxy puts it in.

    Rate limits and the audit log use this address."""

    def __init__(self, app: ASGIApp, header: str) -> None:
        self.app = app
        self.header = header.lower().encode("latin-1")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            values = [v for k, v in scope["headers"] if k == self.header]
            try:
                # Exactly one: with more, there is no telling which one the proxy wrote.
                (value,) = values
                address = str(ip_address(value.decode("latin-1").strip()))
            except ValueError:
                pass  # such as the host's own health check
            else:
                # In place: the middleware around this one reads what the router adds to it.
                scope["client"] = (address, 0)
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool) -> None:
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "no-referrer")
                if self.hsts:
                    headers.setdefault(
                        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)
