"""Migration 0019: every refresh family still in use becomes a session, so nobody is signed out
by the deploy; Google-only accounts survive a downgrade."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.factories import make_user
from tests.integration.test_audit_migration import _migrate

Sessions = async_sessionmaker[AsyncSession]
NOW = datetime.now(UTC)


@pytest.fixture
async def before_0019(engine: AsyncEngine, sessions: Sessions) -> AsyncIterator[dict[str, UUID]]:
    async with sessions() as s:
        user = await make_user(s)
        await s.commit()
    await _migrate(engine, "downgrade", "0018")
    families = {name: uuid4() for name in ("active", "rotated", "logged_out", "expired", "old")}
    # (family, created, expires, revoked): a family's tokens, oldest first.
    tokens = [
        ("active", NOW - timedelta(days=3), NOW + timedelta(days=27), None),
        ("rotated", NOW - timedelta(days=20), NOW + timedelta(days=10), NOW - timedelta(days=2)),
        ("rotated", NOW - timedelta(days=2), NOW + timedelta(days=28), None),
        ("logged_out", NOW - timedelta(days=5), NOW + timedelta(days=25), NOW - timedelta(days=1)),
        ("expired", NOW - timedelta(days=40), NOW - timedelta(days=10), None),
        ("old", NOW - timedelta(days=100), NOW - timedelta(days=70), NOW - timedelta(days=99)),
        ("old", NOW - timedelta(days=1), NOW + timedelta(days=29), None),
    ]
    try:
        async with engine.begin() as conn:
            for family, created, expires, revoked in tokens:
                await conn.execute(
                    text(
                        "INSERT INTO refresh_tokens (id, user_id, token_hash, family_id,"
                        " expires_at, revoked_at, created_at) VALUES (:id, :user, :hash,"
                        " :family, :expires, :revoked, :created)"
                    ),
                    {
                        "id": uuid4(),
                        "user": user.id,
                        "hash": uuid4().hex + uuid4().hex,
                        "family": families[family],
                        "expires": expires,
                        "revoked": revoked,
                        "created": created,
                    },
                )
        yield families | {"user": user.id}
    finally:
        await _migrate(engine, "upgrade", "head")


async def test_families_in_use_become_sessions(
    engine: AsyncEngine, before_0019: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0019")
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT * FROM auth_sessions"))).mappings().all()
    found = {row["id"]: row for row in rows}
    print({"sessions_backfilled": len(found)})
    assert set(found) == {before_0019["active"], before_0019["rotated"], before_0019["old"]}
    rotated = found[before_0019["rotated"]]
    assert rotated["auth_method"] == "password"
    assert abs(rotated["created_at"] - (NOW - timedelta(days=20))) < timedelta(seconds=1)
    assert abs(rotated["last_used_at"] - (NOW - timedelta(days=2))) < timedelta(seconds=1)
    assert rotated["expires_at"] - rotated["created_at"] == timedelta(days=90)
    # Begun 100 days ago, but never ended sooner than its current token would be.
    old = found[before_0019["old"]]
    assert abs(old["expires_at"] - (NOW + timedelta(days=29))) < timedelta(seconds=1)


async def test_google_only_accounts_survive_a_downgrade(
    engine: AsyncEngine, before_0019: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0019")
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE users SET password_hash = NULL WHERE id = :id"),
            {"id": before_0019["user"]},
        )
    await _migrate(engine, "downgrade", "0018")
    async with engine.connect() as conn:
        hashed = await conn.scalar(
            text("SELECT password_hash FROM users WHERE id = :id"), {"id": before_0019["user"]}
        )
    assert hashed == "!"
