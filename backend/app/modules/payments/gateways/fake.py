"""A gateway for tests and local work: a small page with Pay, Decline and Leave. No money, no
outside calls, and everything is forgotten when the process ends. Never when hosted
(app/core/config.py)."""

import datetime as dt
import hashlib
import hmac
import itertools
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from decimal import Decimal

from app.modules.payments.ports import (
    BadSignature,
    Callback,
    Checkout,
    CheckoutRequest,
    GatewayRefused,
    GatewayTransaction,
    RateQuote,
)

INTEGRATION = "1"


@dataclass
class FakeOrder:
    request: CheckoutRequest
    transactions: list[GatewayTransaction] = field(default_factory=list)


class FakeGateway:
    name = "fake"
    integrations = frozenset({INTEGRATION})

    def __init__(self, page_url: str, secret: str = "only-for-tests") -> None:
        self.page_url = page_url  # with {order_id}
        self.orders: dict[str, FakeOrder] = {}
        self.refunds: dict[str, GatewayTransaction] = {}
        self._secret = secret.encode()
        self._numbers = itertools.count(1)
        # Order numbers stay unique in a database that outlives this process.
        self._run = f"{dt.datetime.now(dt.UTC):%y%m%d%H%M%S%f}"

    async def create_checkout(self, attempt: CheckoutRequest) -> Checkout:
        order_id = f"{self._run}-{next(self._numbers)}"
        self.orders[order_id] = FakeOrder(attempt)
        return Checkout(order_id, self.page_url.format(order_id=order_id))

    def decide(self, order_id: str, *, success: bool) -> GatewayTransaction:
        """The payer pressed Pay or Decline."""
        order = self.orders[order_id]
        transaction = GatewayTransaction(
            id=f"{self._run}-t{next(self._numbers)}",
            order_id=order_id,
            amount_minor=order.request.amount.amount_minor,
            currency=order.request.amount.currency,
            integration_id=INTEGRATION,
            success=success,
            pending=False,
        )
        order.transactions.append(transaction)
        return transaction

    def message(self, transaction: GatewayTransaction) -> tuple[bytes, dict[str, str]]:
        """The signed message about it: a body and its query."""
        body = json.dumps(transaction.__dict__).encode()
        return body, {"hmac": hmac.new(self._secret, body, hashlib.sha256).hexdigest()}

    def read_callback(self, body: bytes, query: Mapping[str, str]) -> Callback:
        expected = hmac.new(self._secret, body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected.encode(), query.get("hmac", "").encode()):
            raise BadSignature
        return Callback(expected, GatewayTransaction(**json.loads(body)))

    async def find_by_order(self, order_id: str) -> GatewayTransaction | None:
        order = self.orders.get(order_id)
        return order.transactions[-1] if order and order.transactions else None

    async def get_transaction(self, transaction_id: str) -> GatewayTransaction:
        if transaction_id in self.refunds:
            return self.refunds[transaction_id]
        for order in self.orders.values():
            for transaction in order.transactions:
                if transaction.id == transaction_id:
                    return transaction
        raise GatewayRefused(404)

    async def refund(self, transaction_id: str, amount_minor: int) -> GatewayTransaction:
        paid = await self.get_transaction(transaction_id)
        if amount_minor > paid.amount_minor - paid.refunded_minor:
            raise GatewayRefused(400)
        order = self.orders[paid.order_id]
        order.transactions[order.transactions.index(paid)] = replace(
            paid, refunded_minor=paid.refunded_minor + amount_minor
        )
        refund = replace(
            paid,
            id=f"{self._run}-t{next(self._numbers)}",
            amount_minor=amount_minor,
            child=True,
            refunded_minor=0,
        )
        self.refunds[refund.id] = refund
        return refund


class FixedRate:
    """An exchange rate that needs no outside service."""

    def __init__(self, rate: str = "50") -> None:
        self.rate = Decimal(rate)

    async def fetch(self, base: str, quote: str) -> RateQuote:
        return RateQuote(self.rate, dt.datetime.now(dt.UTC).date())
