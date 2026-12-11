"""Suspend a provider and approve their tour at the same moment, on real connections."""

import asyncio
from collections.abc import AsyncIterator

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.errors import ConflictError
from app.modules.audit.models import AuditEvent
from app.modules.catalog.models import Category, Destination
from app.modules.providers.service import ProviderService
from app.modules.tours.models import Tour, TourStatus
from app.modules.tours.moderation import TourModerationService
from app.modules.users.models import ApprovalStatus, ProviderProfile, User, UserRole
from tests.factories import make_provider, make_tour, make_user

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions(engine: AsyncEngine) -> AsyncIterator[Sessions]:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    yield maker
    async with maker() as s:  # these rows are really committed, so remove them
        for model in (Tour, Category, Destination, AuditEvent, User):
            await s.execute(delete(model))
        await s.commit()


async def test_a_suspended_provider_never_ends_up_published(sessions: Sessions) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        pairs = []
        for _ in range(8):
            provider = await make_provider(s)
            tour = await make_tour(s, provider, status=TourStatus.pending_review)
            assert provider.provider_profile is not None
            pairs.append((provider.provider_profile.id, tour.id))
        await s.commit()

    async def suspend(profile_id: object) -> None:
        async with sessions() as s:
            await ProviderService(s).suspend(profile_id, admin, None)  # type: ignore[arg-type]

    async def approve(tour_id: object) -> None:
        async with sessions() as s:
            try:
                await TourModerationService(s).approve(tour_id, admin, None)  # type: ignore[arg-type]
            except ConflictError as exc:
                assert exc.code == "PROVIDER_NOT_APPROVED"

    for profile_id, tour_id in pairs:
        await asyncio.gather(approve(tour_id), suspend(profile_id))

    async with sessions() as s:
        for profile_id, tour_id in pairs:
            profile = await s.get(ProviderProfile, profile_id)
            tour = await s.get(Tour, tour_id)
            assert profile is not None and tour is not None
            assert profile.approval_status is ApprovalStatus.suspended
            assert tour.status is not TourStatus.published


async def test_approve_waits_for_a_suspension_in_progress(sessions: Sessions) -> None:
    async with sessions() as s:
        admin = await make_user(s, role=UserRole.admin)
        provider = await make_provider(s)
        tour = await make_tour(s, provider, status=TourStatus.pending_review)
        await s.commit()
    assert provider.provider_profile is not None

    async with sessions() as suspending, sessions() as approving:
        profile = await suspending.get(
            ProviderProfile, provider.provider_profile.id, with_for_update=True
        )
        assert profile is not None
        profile.approval_status = ApprovalStatus.suspended
        await suspending.flush()
        task = asyncio.create_task(TourModerationService(approving).approve(tour.id, admin, None))
        await asyncio.sleep(0.3)
        assert not task.done()  # blocked on the provider row
        await suspending.commit()
        with pytest.raises(ConflictError) as exc:
            await task
        assert exc.value.code == "PROVIDER_NOT_APPROVED"
