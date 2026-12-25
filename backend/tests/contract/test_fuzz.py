"""Odd requests, valid and invalid ones, to every operation, through a real server and database.

Whatever comes in, the answer is never a 500, and it is always one that docs/openapi.json
describes: the status, the error code and the shape of the body."""

import asyncio
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from datetime import date as date_type
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import schemathesis
import uvicorn
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import SecretStr
from schemathesis import GenerationMode
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from uuid6 import uuid7

from app.contracts.notifications import Category as NotificationCategory
from app.contracts.notifications import Priority
from app.core.config import get_settings
from app.core.outbox import OutboxEvent, OutboxStatus
from app.gateway.identity import api_keys
from app.main import create_app
from app.modules.auth.models import AuthSession
from app.modules.bookings.models import BookingStatus
from app.modules.cancellation.models import CancellationPolicy, CancellationPolicyRule
from app.modules.gateway_admin.models import ApiKey, GatewayBlock
from app.modules.notifications.models import Notification
from app.modules.payments.models import (
    ExchangeRate,
    Payment,
    PaymentAttempt,
    PaymentEarning,
    PaymentRefund,
    PayoutDetails,
)
from app.modules.payments.vault import BankAccount, Vault
from app.modules.tours.models import TourStatus
from app.modules.users.models import UserRole
from scripts.access_matrix import ACCESS, Access
from scripts.export_openapi import build_openapi
from tests.conftest import delete_everything
from tests.contract.checks import undocumented
from tests.factories import (
    make_booking,
    make_catalog,
    make_media,
    make_payout,
    make_provider,
    make_review,
    make_suggestion,
    make_tour,
    make_tour_date,
    make_user,
)
from tests.helpers import auth_headers

PAYOUT_KEY = "a-key-only-for-tests-with-enough-characters"
SCHEMA = schemathesis.openapi.from_dict(build_openapi())
CHECKS = [
    not_a_server_error,
    status_code_conformance,
    content_type_conformance,
    response_schema_conformance,
]


async def _rows(session: AsyncSession) -> tuple[dict[Access, dict[str, str]], dict[str, str]]:
    """Accounts to call as, and ids of real objects, under the names the API gives them."""
    admin = await make_user(session, role=UserRole.admin)
    traveler, provider = await make_user(session), await make_provider(session)
    spare = await make_provider(session)  # for admins to suspend, so the others keep working
    category, destination = await make_catalog(session)
    tour = await make_tour(
        session, provider, status=TourStatus.published, category=category, destination=destination
    )
    await session.refresh(tour, ["images"])
    draft = await make_tour(session, provider, category=category, destination=destination)
    date = await make_tour_date(session, tour)
    past = await make_tour_date(session, tour, days_from_now=-3)
    booking = await make_booking(session, traveler, tour, date)
    done = await make_booking(session, traveler, tour, past, status=BookingStatus.completed)
    review = await make_review(session, done)
    upload = await make_media(session, traveler, purpose="avatar", status="pending")
    dead = OutboxEvent(
        id=uuid7(), type="TourApproved", version=1, payload={}, status=OutboxStatus.dead
    )
    session.add(dead)
    notice = Notification(
        recipient_id=str(traveler.id),
        type="booking_accepted",
        category=NotificationCategory.bookings,
        priority=Priority.high,
        data={},
        title="Booking accepted",
        body="Nile Cruise is confirmed.",
        in_app=True,
        idempotency_key=f"test:{uuid7()}",
    )
    session.add(notice)
    # A documentation network: it never blocks the fuzzing client.
    block = GatewayBlock(network="192.0.2.0/24", reason="test")
    session.add(block)
    signed_in = AuthSession(
        id=uuid7(),
        user_id=traveler.id,
        auth_method="password",
        expires_at=datetime.now(UTC) + timedelta(days=90),
    )
    raw = api_keys.generate_key("test")
    key = ApiKey(
        id=uuid7(),
        name="fuzz",
        prefix=raw.prefix,
        key_hash=raw.key_hash,
        scopes=["metrics:read"],
    )
    policy = CancellationPolicy(
        name="Fuzzed",
        description="x",
        rules=[CancellationPolicyRule(min_hours_before=0, penalty_percent=100)],
    )
    rate = ExchangeRate(
        base="USD", quote="EGP", day=date_type(2026, 12, 1), rate=Decimal(90), status="held"
    )
    session.add_all([signed_in, key, policy, rate])
    assert spare.provider_profile is not None and provider.provider_profile is not None
    now = datetime.now(UTC)
    payment = Payment(
        reference_type="booking",
        reference_id=done.id,
        payer_id=traveler.id,
        payee_id=provider.provider_profile.id,
        mode="test",
        price_minor=10_000,
        price_currency="USD",
        rate=Decimal(50),
        rate_day=date_type(2026, 12, 1),
        amount_minor=500_000,
        currency="EGP",
        commission_percent=10,
        state="paid",
        paid_at=now,
        needs_attention="refund_failed",
    )
    session.add(payment)
    await session.flush()
    paid = {"payment_id": payment.id, "gateway": "fake"}
    attempt = PaymentAttempt(
        **paid,
        mode="test",
        status="paid",
        gateway_order_id="fuzz-order",
        gateway_transaction_id="fuzz",
        expires_at=now,
        finished_at=now,
    )
    refund = PaymentRefund(
        **paid, transaction_id="fuzz", amount_minor=100, reason="admin", status="needs_attention"
    )
    earning = PaymentEarning(
        payment_id=payment.id,
        payee_id=payment.payee_id,
        mode="test",
        currency="EGP",
        limit_minor=500_000,
        kept_minor=500_000,
        commission_minor=50_000,
        share_minor=450_000,
        revision=1,
        closed_at=now,
        ready_at=now,
    )
    # Of the provider that admins open. The other one saves theirs.
    account = BankAccount("Nile Trips LLC", "Banque Misr", "EG380019000500000000263180002")
    details = PayoutDetails(
        payee_id=spare.provider_profile.id,
        secret=Vault([PAYOUT_KEY]).seal(spare.provider_profile.id, account),
        last4="0002",
        changed_at=now,
    )
    session.add_all([attempt, refund, earning, details])
    suggestion = await make_suggestion(session, date, provider)
    receipt = await make_payout(session, provider)
    prepared = await make_payout(
        session, spare, status="draft", number=None, issued_at=None, transfer_date=None,
        bank_reference=None,
    )  # fmt: skip
    await session.commit()
    p = auth_headers(provider)
    accounts = {
        Access.public: {},
        Access.session: {},
        Access.user: auth_headers(traveler),
        Access.traveler: auth_headers(traveler),
        Access.provider: p,
        Access.profile_editor: p,
        Access.approved: p,
        Access.admin: auth_headers(admin),
    }
    ids = {
        "user_id": spare.id,
        "provider_id": spare.provider_profile.id,
        "category_id": category.id,
        "destination_id": destination.id,
        "tour_id": tour.id,
        "draft_id": draft.id,
        "tour_date_id": date.id,
        "image_id": tour.images[0].id,
        "booking_id": booking.id,
        "review_id": review.id,
        "event_id": dead.id,
        "notification_id": notice.id,
        "media_id": upload.id,
        "block_id": block.id,
        "session_id": signed_in.id,
        "key_id": key.id,
        "policy_id": policy.id,
        "rate_id": rate.id,
        "payment_id": payment.id,
        "refund_id": refund.id,
        "payout_id": prepared.id,
        "receipt_id": receipt.id,
        "suggestion_id": suggestion.id,
    }
    return accounts, {name: str(value) for name, value in ids.items()}


def _with_session(url: str, work: Any) -> Any:
    async def run() -> Any:
        engine = create_async_engine(url)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                return await work(session)
        finally:
            await engine.dispose()

    return asyncio.run(run())


@pytest.fixture(scope="module")
def server(migrated_db: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    media: Path = tmp_path_factory.mktemp("media")
    settings = get_settings().model_copy(
        update={
            "media_root": str(media),
            "media_local_private_root": str(media / "private"),
            "payout_details_key": SecretStr(PAYOUT_KEY),
        }
    )
    app = create_app(settings)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, lifespan="off")
    api = uvicorn.Server(config)
    thread = threading.Thread(target=api.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not api.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert api.started
    yield f"http://127.0.0.1:{api.servers[0].sockets[0].getsockname()[1]}"
    api.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def world(server: str, migrated_db: str) -> Iterator[Any]:
    yield _with_session(migrated_db, _rows)
    _with_session(migrated_db, delete_everything)


@pytest.mark.parametrize("operation", ACCESS)
def test_odd_input_is_handled(server: str, world: Any, operation: str) -> None:
    method, path = operation.split()
    access = ACCESS[operation]
    accounts, ids = world
    if access is Access.approved:
        ids = ids | {"tour_id": ids["draft_id"]}  # the one that can be edited
    if access is Access.provider:
        ids = ids | {"payout_id": ids["receipt_id"]}
    target = SCHEMA[path][method]
    cases = target.as_strategy()
    if target.definition.raw.get("parameters") or target.body:
        cases = cases | target.as_strategy(GenerationMode.NEGATIVE)

    @given(case=cases, use_real_ids=st.sampled_from([True, True, True, False]))
    @settings(
        max_examples=30,
        deadline=None,
        derandomize=True,
        database=None,
        suppress_health_check=list(HealthCheck),
    )
    def check(case: schemathesis.Case, use_real_ids: bool) -> None:
        if use_real_ids:
            case.path_parameters = {name: ids[name] for name in case.path_parameters or {}}
            if isinstance(case.body, dict):
                case.body |= {name: ids[name] for name in case.body.keys() & ids.keys()}
        response = case.call(base_url=server, headers=accounts[access])
        case.validate_response(response, checks=CHECKS)
        sent = case.formatted_path
        assert undocumented(method, sent, response.status_code, response.json) is None

    check()
