"""Who is calling from where: the visitor's address and whether the edge sent the request
(GW§6.2)."""

import ipaddress
import secrets
from collections.abc import Sequence

from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Receive, Scope, Send

VISITOR_IP_HEADER = b"x-visitor-ip"
EDGE_SECRET_HEADER = b"x-proxy-secret"


class ClientAddress:
    """Find the visitor's address. Rate limits, the block list and the audit log use it.

    Visitors of the website reach the API through the website's own server (the edge), which
    sends their address together with a secret. Any secret of the ring is accepted, so it can
    change without downtime. Without one the address is made up, and the one the API's own
    hosting proxy writes into `header` counts. Marks `scope["state"]["edge"]`."""

    def __init__(
        self,
        app: ASGIApp,
        header: str | None,
        proxy_secret: str | Sequence[str] | None = None,
    ) -> None:
        self.app = app
        self.header = header.lower().encode("latin-1") if header else None
        ring = [proxy_secret] if isinstance(proxy_secret, str) else list(proxy_secret or ())
        self.secrets = [s.encode() for s in ring if s]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            state = scope.setdefault("state", {})
            edge = self._from_edge(scope)
            state["edge"] = edge
            address = (self._address(scope, VISITOR_IP_HEADER) if edge else None) or (
                self._address(scope, self.header)
            )
            if address:
                # In place: the middleware around this one reads what the router adds to it.
                scope["client"] = (address, 0)
        await self.app(scope, receive, send)

    def _from_edge(self, scope: Scope) -> bool:
        sent = self._single(scope, EDGE_SECRET_HEADER)
        if not self.secrets or sent is None:
            return False
        # Every secret is compared, so the time taken does not tell which one matched.
        matches = [secrets.compare_digest(sent, secret) for secret in self.secrets]
        return any(matches)

    def _address(self, scope: Scope, header: bytes | None) -> str | None:
        value = self._single(scope, header)
        try:
            return str(ipaddress.ip_address(value.decode("latin-1").strip())) if value else None
        except ValueError:
            return None

    @staticmethod
    def _single(scope: Scope, header: bytes | None) -> bytes | None:
        """None with more than one: there is no telling which one the proxy wrote. Also None
        without any, such as in the host's own health check."""
        values: list[bytes] = [v for k, v in scope["headers"] if k == header]
        return values[0] if len(values) == 1 else None


def client_ip(connection: HTTPConnection) -> str:
    """Who an address limit counts: the address, or its /64 for IPv6. The audit log keeps the
    full address."""
    host = connection.client.host if connection.client else "unknown"
    return network_of(host)


def network_of(host: str) -> str:
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    if isinstance(address, ipaddress.IPv4Address):
        return str(address)
    if address.ipv4_mapped:
        return str(address.ipv4_mapped)
    # One home or phone gets a whole /64 and could use a new address for every request.
    return str(ipaddress.IPv6Network((address, 64), strict=False))
