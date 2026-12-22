"""Everything the analytics service runs with, built once by the host (app/main.py)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated

from fastapi import Depends, Request

from app.contracts.analytics import AnalyticsConfig
from app.core.clock import utc_now
from app.modules.analytics.ports import (
    AnalyticsMetrics,
    HistorySource,
    RequestContext,
    SubjectResolver,
)
from app.modules.analytics.visits import Salts


@dataclass
class AnalyticsContext:
    config: AnalyticsConfig
    subjects: SubjectResolver
    request_context: RequestContext
    history: tuple[HistorySource, ...] = ()
    enabled: bool = True  # off: nothing new is collected; totals and cleanup go on
    raw_days: int = 90
    detail_months: int = 25
    max_rows: int = 600_000
    own_hosts: frozenset[str] = frozenset()  # coming from these is not coming from elsewhere
    metrics: AnalyticsMetrics | None = None
    clock: Callable[[], datetime] = field(default=utc_now)
    salts: Salts = field(default_factory=Salts)

    def count(self, source: str, outcome: str, count: int = 1) -> None:
        if self.metrics is not None and count:
            self.metrics.analytics(source, outcome, count)


def get_analytics(request: Request) -> AnalyticsContext:
    analytics: AnalyticsContext = request.app.state.analytics
    return analytics


AnalyticsDep = Annotated[AnalyticsContext, Depends(get_analytics)]
