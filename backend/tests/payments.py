"""Payments for tests: the fake gateway, switched on for an app or on its own."""

import asyncio
import dataclasses
from collections.abc import Callable
from typing import Any

from app.core.config import get_settings
from app.integrations.payments import payments_context
from app.modules.payments.context import PaymentsContext
from app.modules.payments.gateways.fake import FakeGateway
from app.modules.payments.ports import GatewayTransaction


class Payments:
    """The context, its gateway and the alerts it sent."""

    def __init__(self, **changes: Any) -> None:
        self.alerts: list[tuple[str, str, str]] = []

        async def alert(kind: str, subject: str, text: str) -> None:
            self.alerts.append((kind, subject, text))

        settings = get_settings().model_copy(
            update={"payments": "test", "payments_gateway": "fake", "site_url": "http://site"}
        )
        context = payments_context(settings, None, alert)
        self.context: PaymentsContext = dataclasses.replace(context, **changes)

    @property
    def gateway(self) -> FakeGateway:
        assert isinstance(self.context.gateway, FakeGateway)
        return self.context.gateway

    @property
    def last_order(self) -> str:
        return list(self.gateway.orders)[-1]

    def pay(self, order_id: str | None = None, *, success: bool = True) -> GatewayTransaction:
        """The payer pressed Pay (or Decline) on the gateway's page. Nobody was told yet."""
        return self.gateway.decide(order_id or self.last_order, success=success)

    def message(self, found: GatewayTransaction, **changes: Any) -> tuple[bytes, dict[str, str]]:
        return self.gateway.message(dataclasses.replace(found, **changes))


class Slow:
    """Holds every answer of a gateway back until `go`, and counts the questions."""

    def __init__(self, call: Callable[..., Any]) -> None:
        self.call, self.asked, self.go = call, asyncio.Event(), asyncio.Event()

    async def __call__(self, *args: Any) -> Any:
        self.asked.set()
        await self.go.wait()
        return await self.call(*args)
