"""Old refresh tokens, sessions and reset codes are deleted; nothing that still counts is."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.clock import utc_now
from app.modules.auth.cleanup import KEEP, delete_old_sign_ins
from app.modules.auth.models import AuthSession, PasswordResetToken, RefreshToken
from app.modules.auth.service import RESET_DAY
from app.modules.users.models import User
from tests.factories import make_user
from tests.integration.test_sessions import login, refresh

Sessions = async_sessionmaker[AsyncSession]
LONG_AGO = timedelta(days=60)
JUST_OVER, JUST_UNDER = KEEP + timedelta(minutes=1), KEEP - timedelta(minutes=1)


async def _sign_in(s: AsyncSession, user: User, *expired_ago: timedelta) -> UUID:
    """A session with tokens that ended so long ago, each replaced by the next."""
    now = utc_now()
    family = uuid4()
    started = now - LONG_AGO
    s.add(
        AuthSession(
            id=family,
            user_id=user.id,
            auth_method="password",
            created_at=started,
            last_used_at=started,
            expires_at=started + timedelta(days=90),
        )
    )
    previous: RefreshToken | None = None
    for ago in expired_ago:
        token = RefreshToken(
            user_id=user.id,
            token_hash=uuid4().hex,
            family_id=family,
            created_at=now - ago - timedelta(days=30),
            expires_at=now - ago,
        )
        s.add(token)
        await s.flush()
        if previous is not None:
            previous.replaced_by_id, previous.revoked_at = token.id, token.created_at
        previous = token
    await s.flush()
    return family


async def _left(s: AsyncSession, family: UUID) -> tuple[bool, int]:
    s.expire_all()
    found = await s.scalar(select(AuthSession.id).where(AuthSession.id == family))
    tokens = (await s.scalars(select(RefreshToken).where(RefreshToken.family_id == family))).all()
    return found is not None, len(tokens)


async def test_what_ended_long_ago_goes_and_the_rest_stays(sessions: Sessions) -> None:
    async with sessions() as s:
        user = await make_user(s)
        ended = await _sign_in(s, user, JUST_OVER + timedelta(hours=1), JUST_OVER)
        recent = await _sign_in(s, user, JUST_UNDER)
        in_use = await _sign_in(s, user, JUST_OVER, -timedelta(days=20))
        await s.commit()
    assert await delete_old_sign_ins(sessions, utc_now()) == 3 + 1
    async with sessions() as s:
        assert await _left(s, ended) == (False, 0)
        assert await _left(s, recent) == (True, 1)
        assert await _left(s, in_use) == (True, 1)  # its first token only
    assert await delete_old_sign_ins(sessions, utc_now()) == 0


async def test_a_session_stays_until_its_last_token_is_gone(sessions: Sessions) -> None:
    """A token without its session would get a new one at the next refresh."""
    async with sessions() as s:
        user = await make_user(s)
        family = await _sign_in(s, user, JUST_OVER + timedelta(hours=1), JUST_OVER)
        await s.commit()
    await delete_old_sign_ins(sessions, utc_now(), limit=1)
    async with sessions() as s:
        assert await _left(s, family) == (True, 1)
    await delete_old_sign_ins(sessions, utc_now(), limit=1)
    async with sessions() as s:
        assert await _left(s, family) == (False, 0)


async def test_reset_codes_go_too(sessions: Sessions) -> None:
    now = utc_now()
    async with sessions() as s:
        user = await make_user(s)
        for ago in (JUST_OVER, JUST_UNDER):
            s.add(
                PasswordResetToken(
                    user_id=user.id, token_hash=uuid4().hex, expires_at=now - ago, created_at=now
                )
            )
        await s.commit()
    assert await delete_old_sign_ins(sessions, now) == 1


async def test_rows_that_someone_holds_wait_for_the_next_run(sessions: Sessions) -> None:
    async with sessions() as s:
        user = await make_user(s)
        family = await _sign_in(s, user, JUST_OVER)
        await s.commit()
    async with sessions() as holder:
        stmt = select(RefreshToken).where(RefreshToken.family_id == family).with_for_update()
        await holder.execute(stmt)
        async with asyncio.timeout(10):
            assert await delete_old_sign_ins(sessions, utc_now()) == 0
    assert await delete_old_sign_ins(sessions, utc_now()) == 2


async def test_a_held_token_that_was_replaced_is_not_waited_for(sessions: Sessions) -> None:
    """Deleting its successor changes it too. The request that holds it may want that one next."""
    async with sessions() as s:
        user = await make_user(s)
        family = await _sign_in(s, user, JUST_OVER + timedelta(hours=1), JUST_OVER)
        await s.commit()
    tokens = select(RefreshToken).where(RefreshToken.family_id == family)
    async with sessions() as holder:
        first = tokens.where(RefreshToken.replaced_by_id.is_not(None)).with_for_update()
        assert (await holder.scalars(first)).one()
        async with asyncio.timeout(10):
            assert await delete_old_sign_ins(sessions, utc_now()) == 0
        assert len((await holder.scalars(tokens.with_for_update(nowait=True))).all()) == 2
    assert await delete_old_sign_ins(sessions, utc_now()) == 3


async def test_a_session_in_use_goes_on_after_the_clean_up(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    user = await make_user(db_session)
    here = await login(client, user)
    in_test = async_sessionmaker(
        bind=db_session.bind, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    assert await delete_old_sign_ins(in_test, utc_now()) == 0
    assert (await refresh(client, here["refresh"])).status_code == 200


def test_reset_codes_are_kept_as_long_as_the_daily_limit_counts_them() -> None:
    assert KEEP > RESET_DAY
