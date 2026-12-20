import re
import secrets
from collections.abc import Sequence
from ipaddress import ip_address

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_response

DEFAULT_MAX_BODY = 1_048_576  # 1 MB for JSON
IMAGE_MAX_BODY = 5 * 1_048_576 + 65_536  # a 5 MB image plus multipart overhead
_IMAGE_UPLOAD_PATH = re.compile(r"^/api/v1/provider/tours/[^/]+/images$")


BodyLimits = Sequence[tuple[re.Pattern[str], int]]


class BodySizeLimitMiddleware:
    """Reject request bodies over the limit with 413, using Content-Length or streamed bytes.

    `limits`: bigger limits for some paths, such as file uploads. The first match counts."""

    def __init__(self, app: ASGIApp, limits: BodyLimits = ()) -> None:
        self.app = app
        self.limits = [(_IMAGE_UPLOAD_PATH, IMAGE_MAX_BODY), *limits]

    def _limit_for(self, path: str) -> int:
        return next((n for pattern, n in self.limits if pattern.match(path)), DEFAULT_MAX_BODY)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope["path"])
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


VISITOR_IP_HEADER = b"x-visitor-ip"
PROXY_SECRET_HEADER = b"x-proxy-secret"


class ClientIpMiddleware:
    """Find the visitor's address. Rate limits and the audit log use it.

    Visitors of the website reach the API through the website's own server (frontend/worker), which
    sends their address together with a secret. Without the right secret the address is made up, and
    the one counts that the API's own hosting proxy writes into `header`."""

    def __init__(self, app: ASGIApp, header: str | None, proxy_secret: str | None = None) -> None:
        self.app = app
        self.header = header.lower().encode("latin-1") if header else None
        self.proxy_secret = proxy_secret.encode() if proxy_secret else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            address = self._from_website(scope) or self._address(scope, self.header)
            if address:
                # In place: the middleware around this one reads what the router adds to it.
                scope["client"] = (address, 0)
        await self.app(scope, receive, send)

    def _from_website(self, scope: Scope) -> str | None:
        sent = self._single(scope, PROXY_SECRET_HEADER)
        if not self.proxy_secret or sent is None:
            return None
        if not secrets.compare_digest(sent, self.proxy_secret):
            return None
        return self._address(scope, VISITOR_IP_HEADER)

    def _address(self, scope: Scope, header: bytes | None) -> str | None:
        value = self._single(scope, header)
        try:
            return str(ip_address(value.decode("latin-1").strip())) if value else None
        except ValueError:
            return None

    @staticmethod
    def _single(scope: Scope, header: bytes | None) -> bytes | None:
        """None with more than one: there is no telling which one the proxy wrote. Also None
        without any, such as in the host's own health check."""
        values: list[bytes] = [v for k, v in scope["headers"] if k == header]
        return values[0] if len(values) == 1 else None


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
