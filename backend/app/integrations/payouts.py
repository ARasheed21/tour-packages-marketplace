"""The marketplace side of payouts: a payee is a provider's profile, a line is a booking. And the
routes for our team, who send the money, and for the provider, who gets it."""

import uuid
from collections.abc import Sequence
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.events import (
    PayoutCancelledData,
    PayoutIssuedData,
    PayoutProblemReportedData,
    PayoutProblemSolvedData,
    PayoutUnansweredData,
)
from app.contracts.media import MediaView
from app.contracts.payments import PaymentMode, PayoutStatus
from app.core.deps import AdminUser, ProviderUser, SessionDep
from app.core.error_catalog import documents
from app.core.errors import UnprocessableError
from app.core.outbox import publish
from app.core.pagination import (
    AdminPage,
    AdminPageInfo,
    Page,
    PageInfo,
    PageParamsDep,
    encode_cursor,
    id_from_cursor,
)
from app.modules.bookings.models import Booking
from app.modules.media import api as media_api
from app.modules.media.api import MediaContext, MediaDep
from app.modules.payments import api as payments_api
from app.modules.payments.api import (
    AdminPayoutOut,
    Payee,
    PaymentsContext,
    PaymentsDep,
    Payout,
    PayoutCancel,
    PayoutChangeOut,
    PayoutCreate,
    PayoutFilters,
    PayoutIssue,
    PayoutNews,
    PayoutNote,
    PayoutNotice,
    PayoutRow,
    ReadyLineOut,
    ReadyLinesOut,
    ReadyPayeeOut,
    ReadyPayeesOut,
    ReceiptOut,
    SettlementOut,
    Sold,
)
from app.modules.providers.events import provider_recipient
from app.modules.providers.service import ProviderService
from app.modules.tours.models import Tour, TourDate
from app.modules.tours.service import provider_id_of
from app.modules.users.models import ApprovalStatus, ProviderProfile

PROOF_PURPOSES = ("payout_proof", "payout_proof_image")
PROOF_TARGET = "payout"  # what a proof is attached to

# --- who gets the money, and what for ----------------------------------------------------------


class ProviderPayees:
    async def lock(self, session: AsyncSession, payee_id: uuid.UUID) -> bool:
        stmt = select(ProviderProfile.id).where(ProviderProfile.id == payee_id).with_for_update()
        return (await session.execute(stmt)).first() is not None

    async def find(
        self, session: AsyncSession, payee_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, Payee]:
        P = ProviderProfile
        rows = await session.execute(
            select(P.id, P.business_name, P.approval_status).where(P.id.in_(payee_ids))
        )
        return {
            payee_id: Payee(name, frozen=approval is ApprovalStatus.suspended)
            for payee_id, name, approval in rows
        }

    async def sold(
        self, session: AsyncSession, reference_type: str, reference_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, Sold]:
        """Only bookings are paid for."""
        stmt = (
            select(Booking.id, Tour.title, TourDate.date, Booking.status)
            .join(Tour, Tour.id == Booking.tour_id)
            .join(TourDate, TourDate.id == Booking.tour_date_id)
            .where(Booking.id.in_(reference_ids))
        )
        return {
            booking_id: Sold(title, day, outcome.value)
            for booking_id, title, day, outcome in await session.execute(stmt)
        }

    async def told(
        self,
        session: AsyncSession,
        what: PayoutNews,
        notice: PayoutNotice,
        actor_id: uuid.UUID | None,
        note: str | None = None,
    ) -> None:
        facts = {
            "payout_id": notice.payout_id,
            "provider_id": notice.payee_id,
            "payout_number": notice.number,
            "payout_total": notice.total.amount_minor * Decimal("0.01"),
            "payout_currency": notice.total.currency,
            "bookings": notice.lines,
            "transfer_date": notice.transfer_date,
            "last4": notice.account_last4,
            "test": notice.mode is PaymentMode.test,
            "provider": await provider_recipient(session, notice.payee_id),
        }
        match what:
            case "issued":
                await publish(session, PayoutIssuedData.model_validate(facts), actor_id=actor_id)
            case "cancelled":
                cancelled = PayoutCancelledData.model_validate(facts | {"reason": note})
                await publish(session, cancelled, actor_id=actor_id)
            case "unanswered":
                asked = PayoutUnansweredData.model_validate(facts)
                await publish(session, asked, actor_id=actor_id)
            case "solved":
                solved = PayoutProblemSolvedData.model_validate(facts | {"note": note})
                await publish(session, solved, actor_id=actor_id)
            case "problem":
                name = (await self.find(session, [notice.payee_id]))[notice.payee_id].name
                problem = PayoutProblemReportedData.model_validate(facts | {"business_name": name})
                await publish(session, problem, actor_id=actor_id)


# --- the bank's confirmation -------------------------------------------------------------------


async def _attach_proof(
    session: AsyncSession, media: MediaContext, payout: Payout, proof_id: uuid.UUID, by: uuid.UUID
) -> None:
    found = (await media_api.views(session, media, [proof_id])).get(proof_id)
    # A missing one, or one of somebody else, is refused by attach.
    purpose = found.purpose if found is not None else PROOF_PURPOSES[0]
    if purpose not in PROOF_PURPOSES:
        raise UnprocessableError(
            "MEDIA_WRONG_PURPOSE", "This file was not uploaded as a bank confirmation."
        )
    await media_api.attach(
        session, media, proof_id, owner_id=by, purpose=purpose, target=(PROOF_TARGET, payout.id)
    )
    payout.proof_id = proof_id


async def _proof(session: AsyncSession, media: MediaContext, payout: Payout) -> MediaView | None:
    if payout.proof_id is None:
        return None
    return (await media_api.views(session, media, [payout.proof_id])).get(payout.proof_id)


async def drop_removed_proof(
    session: AsyncSession, payout_id: uuid.UUID, media_id: uuid.UUID
) -> None:
    """An admin removed the file through the media service (registered in app/main.py). The
    receipt itself stays as it is."""
    payout = await session.get(Payout, payout_id, with_for_update=True)
    if payout is not None and payout.proof_id == media_id:
        payout.proof_id = None


async def is_payee_of(session: AsyncSession, payout_id: uuid.UUID, provider_id: uuid.UUID) -> bool:
    """Whether this provider may see what is attached to the payout."""
    stmt = select(Payout.id).where(Payout.id == payout_id, Payout.payee_id == provider_id)
    return (await session.execute(stmt)).first() is not None


# --- our team ----------------------------------------------------------------------------------

payouts_admin_router = APIRouter(prefix="/admin/payouts", tags=["admin: payments"])
payouts_router = APIRouter(prefix="/provider/payouts", tags=["provider: earnings"])


async def _admin_out(
    session: AsyncSession, payments: PaymentsContext, media: MediaContext, payout: Payout
) -> AdminPayoutOut:
    change = None
    if payout.status == PayoutStatus.draft:
        change = await payments_api.change_of(session, payments, payout)
    lines = await payments_api.lines_of(session, payout.id)
    return AdminPayoutOut.model_validate(
        ReceiptOut.values(payout, lines, await _proof(session, media, payout))
        | {
            "provider_id": payout.payee_id,
            "created_at": payout.created_at,
            "stale": payments_api.is_stale(payments, payout),
            "change": PayoutChangeOut.build(change) if change else None,
        }
    )


@payouts_admin_router.get("/ready", response_model=ReadyPayeesOut)
async def list_ready_providers(
    _: AdminUser, session: SessionDep, payments: PaymentsDep
) -> ReadyPayeesOut:
    """Every provider with money that can be paid out now and isn't in a draft, the most first.
    Suspended ones aren't here."""
    found = await payments_api.list_ready(session, payments)
    return ReadyPayeesOut(
        currency=payments.charge_currency, items=[ReadyPayeeOut.build(one) for one in found]
    )


@payouts_admin_router.get("/ready/{provider_id}", response_model=ReadyLinesOut)
async def get_ready_bookings(
    provider_id: uuid.UUID, _: AdminUser, session: SessionDep, payments: PaymentsDep
) -> ReadyLinesOut:
    """What a payout to this provider can have."""
    provider = await ProviderService(session).get(provider_id)
    balance = await payments_api.balance(session, payments, provider.id, 0)
    lines = await payments_api.ready_lines(session, payments, provider.id)
    return ReadyLinesOut(
        provider_id=provider.id,
        name=provider.business_name,
        mode=balance.mode,
        currency=balance.currency,
        items=[ReadyLineOut.build(line) for line in lines],
        payout_details=balance.payout_details,
    )


@payouts_admin_router.get("", response_model=AdminPage[PayoutRow])
async def list_all_payouts(
    _: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    page: PageParamsDep,
    status: PayoutStatus | None = None,
    provider_id: uuid.UUID | None = None,
    needs_attention: Annotated[
        bool | None,
        Query(description="A provider reported a problem, or a draft is older than a week."),
    ] = None,
) -> AdminPage[PayoutRow]:
    """Newest first, drafts and cancelled ones too."""
    filters = PayoutFilters(provider_id, status, needs_attention)
    items, cursor, total = await _page(session, payments, filters, page.limit, page.cursor)
    return AdminPage[PayoutRow](
        items=items, page=AdminPageInfo(limit=page.limit, next_cursor=cursor, total=total)
    )


async def _page(
    session: AsyncSession,
    payments: PaymentsContext,
    filters: PayoutFilters,
    limit: int,
    cursor: str | None,
) -> tuple[list[PayoutRow], str | None, int]:
    rows, total = await payments_api.list_payouts(
        session, payments, filters, limit, id_from_cursor(cursor)
    )
    items = [
        PayoutRow.build(payout, lines, payments_api.is_stale(payments, payout))
        for payout, lines in rows[:limit]
    ]
    more = len(rows) > limit
    return items, encode_cursor({"id": str(items[-1].id)}) if more else None, total


@payouts_admin_router.post(
    "",
    responses=documents(
        "NOT_FOUND", "PAYOUT_NOTHING_READY", "PAYOUT_CHANGED", "PAYOUT_ACCOUNT_NOT_READY"
    ),
    status_code=status.HTTP_201_CREATED,
    response_model=AdminPayoutOut,
)
async def prepare_payout(
    body: PayoutCreate,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    """Reserve bookings for one transfer, so that nobody pays them twice. What refunds took back
    after earlier payouts is always part of it."""
    payout = await payments_api.prepare(
        session, payments, body.provider_id, body.earning_ids, admin.id
    )
    await session.commit()
    return await _admin_out(session, payments, media, payout)


@payouts_admin_router.get("/{payout_id}", response_model=AdminPayoutOut)
async def get_payout(
    payout_id: uuid.UUID,
    _: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    payout = await payments_api.one(session, payout_id)
    return await _admin_out(session, payments, media, payout)


@payouts_admin_router.post(
    "/{payout_id}/refresh",
    responses=documents(
        "INVALID_STATE_TRANSITION", "PAYOUT_NOTHING_READY", "PAYOUT_ACCOUNT_NOT_READY"
    ),
    response_model=AdminPayoutOut,
)
async def refresh_payout(
    payout_id: uuid.UUID,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    """Bring a draft up to date: bookings that aren't ready any more leave it, and the amounts are
    today's."""
    payout = await payments_api.refresh(session, payments, payout_id, admin.id)
    await session.commit()
    return await _admin_out(session, payments, media, payout)


@payouts_admin_router.post("/{payout_id}/settlement", response_model=SettlementOut)
async def check_settlement(
    payout_id: uuid.UUID, _: AdminUser, session: SessionDep, payments: PaymentsDep
) -> SettlementOut:
    """Ask the payment company whether it has passed the money of these bookings on to us. A hint
    before the transfer: it stops nothing."""
    return SettlementOut.build(await payments_api.settlement(session, payments, payout_id))


@payouts_admin_router.post(
    "/{payout_id}/issue",
    responses=documents(
        "INVALID_STATE_TRANSITION",
        "PAYOUT_CHANGED",
        "PAYOUT_ACCOUNT_NOT_READY",
        "TRANSFER_DATE_INVALID",
        "MEDIA_WRONG_PURPOSE",
        "MEDIA_ALREADY_ATTACHED",
        "MEDIA_NOT_READY",
    ),
    response_model=AdminPayoutOut,
)
async def issue_payout(
    payout_id: uuid.UUID,
    body: PayoutIssue,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    """The transfer was made: give the receipt its number and tell the provider. It can't be
    edited afterwards, only cancelled."""
    payout = await payments_api.issue(
        session,
        payments,
        payout_id,
        body.transfer_date,
        body.bank_reference,
        admin.id,
        already_sent=body.already_sent,
    )
    if body.proof_id is not None:
        await _attach_proof(session, media, payout, body.proof_id, admin.id)
    await session.commit()
    return await _admin_out(session, payments, media, payout)


@payouts_admin_router.post(
    "/{payout_id}/cancel",
    responses=documents("INVALID_STATE_TRANSITION", "PAYOUT_REASON_REQUIRED"),
    response_model=AdminPayoutOut,
)
async def cancel_payout(
    payout_id: uuid.UUID,
    body: PayoutCancel,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    """Its bookings are ready again. A receipt keeps its number and stays readable. One that the
    provider confirmed can't be cancelled."""
    payout = await payments_api.cancel(session, payments, payout_id, body.reason, admin.id)
    await session.commit()
    return await _admin_out(session, payments, media, payout)


@payouts_admin_router.post(
    "/{payout_id}/solve",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=AdminPayoutOut,
)
async def solve_payout_problem(
    payout_id: uuid.UUID,
    body: PayoutNote,
    admin: AdminUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> AdminPayoutOut:
    """The provider reported a problem, and the receipt is right after all. They read the note,
    and can answer again."""
    payout = await payments_api.solve(session, payments, payout_id, body.note, admin.id)
    await session.commit()
    return await _admin_out(session, payments, media, payout)


# --- the provider ------------------------------------------------------------------------------


async def _receipt(session: AsyncSession, media: MediaContext, payout: Payout) -> ReceiptOut:
    lines = await payments_api.lines_of(session, payout.id)
    return ReceiptOut.model_validate(
        ReceiptOut.values(payout, lines, await _proof(session, media, payout))
    )


@payouts_router.get("", response_model=Page[PayoutRow])
async def list_own_payouts(
    user: ProviderUser, session: SessionDep, payments: PaymentsDep, page: PageParamsDep
) -> Page[PayoutRow]:
    """The provider's receipts, newest first, cancelled ones too."""
    filters = PayoutFilters(provider_id_of(user), numbered=True)
    items, cursor, _ = await _page(session, payments, filters, page.limit, page.cursor)
    return Page[PayoutRow](items=items, page=PageInfo(limit=page.limit, next_cursor=cursor))


@payouts_router.get("/{payout_id}", response_model=ReceiptOut)
async def get_own_payout(
    payout_id: uuid.UUID, user: ProviderUser, session: SessionDep, media: MediaDep
) -> ReceiptOut:
    """The receipt. 404 until the money was sent."""
    payout = await payments_api.one(session, payout_id, provider_id_of(user))
    return await _receipt(session, media, payout)


@payouts_router.post(
    "/{payout_id}/confirm",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=ReceiptOut,
)
async def confirm_payout(
    payout_id: uuid.UUID,
    user: ProviderUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> ReceiptOut:
    """The money arrived. Also after a problem was reported."""
    payout = await payments_api.confirm(session, payments, payout_id, provider_id_of(user), user.id)
    await session.commit()
    return await _receipt(session, media, payout)


@payouts_router.post(
    "/{payout_id}/report-problem",
    responses=documents("INVALID_STATE_TRANSITION"),
    response_model=ReceiptOut,
)
async def report_payout_problem(
    payout_id: uuid.UUID,
    body: PayoutNote,
    user: ProviderUser,
    session: SessionDep,
    payments: PaymentsDep,
    media: MediaDep,
) -> ReceiptOut:
    """Something is wrong with it. Our team reads the note and answers."""
    payout = await payments_api.report_problem(
        session, payments, payout_id, provider_id_of(user), body.note, user.id
    )
    await session.commit()
    await payments.alert(
        "payout_problem",
        "A provider says that a payout is wrong",
        f"Payout {payout.number} needs an answer: Admin, Payouts, Needs attention.",
    )
    return await _receipt(session, media, payout)
