"""Exchange rates: one a day, checked before anyone pays with it."""

import datetime as dt
import json
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from uuid6 import uuid7

from app.contracts.audit import AuditEntry
from app.core.errors import ConflictError, NotFoundError
from app.gateway import GatewayError, ResilientClient
from app.modules.payments.context import PaymentsContext
from app.modules.payments.models import ExchangeRate, RateStatus
from app.modules.payments.ports import RateQuote

log = structlog.get_logger()

Sessions = async_sessionmaker[AsyncSession]

SOURCE_URL = "https://open.er-api.com/v6/latest/{base}"
PRICE_CURRENCY = "USD"
MAX_AGE_DAYS = 3
MAX_JUMP = Decimal("0.20")  # further from the last rate than this needs a person
FETCH_EVERY = dt.timedelta(hours=20)
# After a try for somebody who waits, whatever came of it.
TRY_AGAIN = dt.timedelta(minutes=5)
_STEP = Decimal("0.00000001")  # as the column stores it


def convert(price_minor: int, rate: Decimal) -> int:
    """Cents to piastres: both have two decimals. Half a piastre goes up."""
    return int((price_minor * rate).quantize(Decimal(1), ROUND_HALF_UP))


def jumps(rate: Decimal, last: Decimal) -> bool:
    return abs(rate - last) > last * MAX_JUMP


class OpenExchangeRates:
    """ExchangeRate-API's open endpoint: free, no key, one rate a day, and a credit link."""

    def __init__(self, client: ResilientClient) -> None:
        self.client = client

    async def fetch(self, base: str, quote: str) -> RateQuote:
        response = await self.client.get(SOURCE_URL.format(base=base))
        if response.status_code != 200:
            raise ValueError(f"the rate service answered {response.status_code}")
        data = json.loads(response.text, parse_float=Decimal)
        try:
            if data["result"] != "success" or data["base_code"] != base:
                raise ValueError("the rate service answered something else")
            rate = Decimal(data["rates"][quote]).quantize(_STEP, ROUND_HALF_UP)
            day = dt.datetime.fromtimestamp(int(data["time_last_update_unix"]), dt.UTC).date()
        except (KeyError, TypeError, InvalidOperation, OverflowError, OSError) as exc:
            raise ValueError("the rate service answered something else") from exc
        if not rate.is_finite() or rate <= 0:
            raise ValueError("a rate must be above 0")
        return RateQuote(rate, day)


async def latest(
    session: AsyncSession, base: str, quote: str, status: str | None = RateStatus.active
) -> ExchangeRate | None:
    stmt = select(ExchangeRate).where(ExchangeRate.base == base, ExchangeRate.quote == quote)
    if status is not None:
        stmt = stmt.where(ExchangeRate.status == status)
    stmt = stmt.order_by(ExchangeRate.day.desc()).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


def usable(rate: ExchangeRate | None, now: dt.datetime) -> bool:
    return rate is not None and (now.date() - rate.day).days <= MAX_AGE_DAYS


async def held(session: AsyncSession, base: str, quote: str) -> ExchangeRate | None:
    """The newest rate, if it waits for an admin."""
    newest = await latest(session, base, quote, None)
    return newest if newest is not None and newest.status == RateStatus.held else None


async def _save(session: AsyncSession, ctx: PaymentsContext, base: str, quote: str) -> bool:
    """Fetch the newest rate and save it. Commits, also before it asks: no connection is held
    while the service answers. Whether there is a new one."""
    assert ctx.rates is not None
    await session.commit()
    found = await ctx.rates.fetch(base, quote)
    if found.day > ctx.clock().date() + dt.timedelta(days=1):
        # It would look new for as long as that, and hide every later one.
        raise ValueError("a rate from the future")
    last = await latest(session, base, quote)
    if last is not None and last.day > found.day:
        await session.commit()
        return False
    far = last is not None and jumps(found.rate, last.rate)
    saved = await session.execute(
        insert(ExchangeRate)
        .values(
            id=uuid7(),
            base=base,
            quote=quote,
            day=found.day,
            rate=found.rate,
            status=RateStatus.held if far else RateStatus.active,
        )
        .on_conflict_do_nothing(constraint="uq_exchange_rates_base_quote_day")
        .returning(ExchangeRate.id)
    )
    new = saved.scalar_one_or_none() is not None
    await session.commit()
    if new and far and last is not None:
        await ctx.alert(
            "exchange_rate",
            "An exchange rate needs your confirmation",
            f"1 {base} was {last.rate.normalize():f} {quote} and is now "
            f"{found.rate.normalize():f} {quote}, a change of more than 20%.\n\n"
            "It is not used until an admin confirms it on the settings page. Payments go on "
            "with the last rate for 3 days, and then pause.",
        )
    return new


async def _stale(ctx: PaymentsContext, base: str, quote: str) -> None:
    await ctx.alert(
        "exchange_rate_old",
        "Payments are paused: there is no exchange rate",
        f"The newest usable rate from {base} to {quote} is older than {MAX_AGE_DAYS} days, or "
        "there is none. Nobody can start a payment until there is a new one.",
    )


async def refresh_rate(sessions: Sessions, ctx: PaymentsContext) -> int:
    """The scheduled job: a new rate about once a day. Returns how many it saved."""
    base, quote = PRICE_CURRENCY, ctx.charge_currency
    if not ctx.on or ctx.rates is None or base == quote:
        return 0
    now = ctx.clock()
    async with sessions() as session:
        newest = await latest(session, base, quote, None)
        await session.commit()
        if newest is not None and now - newest.created_at < FETCH_EVERY:
            return 0
        try:
            return int(await _save(session, ctx, base, quote))
        finally:
            if not usable(await latest(session, base, quote), now):
                await _stale(ctx, base, quote)
            await session.commit()


async def current(session: AsyncSession, ctx: PaymentsContext, base: str) -> ExchangeRate | None:
    """The rate a payment may start with. Looks for a new one when there is none, such as right
    after payments were turned on. Call it before taking any lock: it commits."""
    quote = ctx.charge_currency
    now = ctx.clock()
    if base == quote:
        return ExchangeRate(base=base, quote=quote, day=now.date(), rate=Decimal(1))
    found = await latest(session, base, quote)
    if not usable(found, now) and ctx.rates is not None:
        await session.commit()  # no connection is held while waiting
        async with ctx.rate_lock:  # one asks, and the others use its answer
            if ctx.rate_tried_at is None or now - ctx.rate_tried_at >= TRY_AGAIN:
                ctx.rate_tried_at = now
                try:
                    await _save(session, ctx, base, quote)
                except (httpx.HTTPError, GatewayError, TimeoutError, ValueError) as exc:
                    log.warning("exchange_rate_failed", error=type(exc).__name__)
        found = await latest(session, base, quote)
    await session.commit()
    return found if usable(found, now) else None


async def rate_for(session: AsyncSession, ctx: PaymentsContext, base: str) -> ExchangeRate:
    """The same for somebody who pays now: without a rate they can't, and our team hears it."""
    found = await current(session, ctx, base)
    if found is None:
        await _stale(ctx, base, ctx.charge_currency)
        raise unavailable()
    return found


def unavailable() -> ConflictError:
    return ConflictError(
        "PAYMENT_UNAVAILABLE", "Paying online isn't possible right now. Please try again later."
    )


async def confirm(
    session: AsyncSession, ctx: PaymentsContext, rate_id: uuid.UUID, admin_id: uuid.UUID
) -> ExchangeRate:
    """An admin has looked at a rate that jumped: payments may use it."""
    stmt = select(ExchangeRate).where(ExchangeRate.id == rate_id).with_for_update()
    rate = (await session.execute(stmt)).scalar_one_or_none()
    if rate is None:
        raise NotFoundError("Exchange rate not found.")
    if rate.status == RateStatus.held:
        rate.status = RateStatus.active
        rate.confirmed_by = admin_id
        await ctx.audit(
            session,
            AuditEntry(
                actor_id=admin_id,
                action="exchange_rate.confirmed",
                entity_type="exchange_rate",
                entity_id=rate.id,
                changes={"status": [RateStatus.held, RateStatus.active]},
                metadata={
                    "base": rate.base,
                    "quote": rate.quote,
                    "rate": f"{rate.rate.normalize():f}",
                },
            ),
        )
    await session.commit()
    return rate
