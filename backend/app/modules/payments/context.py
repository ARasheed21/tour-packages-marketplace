"""Everything the payments module runs with, built once by the host (app/main.py)."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request

from app.contracts.payments import Payable, PaymentMode
from app.core.clock import utc_now
from app.modules.payments.ports import (
    Alert,
    AuditRecorder,
    PayableSource,
    PaymentGateway,
    PaymentMetrics,
    RateSource,
)

# A link is handed out again this long, so two tabs get the same one. An older one may be used
# up at the gateway: then the gateway is asked, and a new link is made.
LINK_REUSE = timedelta(minutes=15)
# The gateway has long answered by then, or the process that asked is gone.
CREATING_FOR = timedelta(minutes=1)


@dataclass
class PaymentsContext:
    mode: PaymentMode | None  # none: payments are off
    gateway: PaymentGateway | None
    payables: PayableSource
    rates: RateSource | None
    callback_url: str
    return_url: Callable[[Payable], str]
    alert: Alert
    audit: AuditRecorder
    metrics: PaymentMetrics | None = None
    wake: Callable[[], None] = lambda: None  # there is a refund to send
    charge_currency: str = "EGP"
    clock: Callable[[], datetime] = utc_now

    @property
    def on(self) -> bool:
        return self.mode is not None and self.gateway is not None

    def count(self, source: str, outcome: str) -> None:
        if self.metrics is not None:
            self.metrics.payment(source, outcome)


def get_payments(request: Request) -> PaymentsContext:
    context: PaymentsContext = request.app.state.payments
    return context


PaymentsDep = Annotated[PaymentsContext, Depends(get_payments)]
