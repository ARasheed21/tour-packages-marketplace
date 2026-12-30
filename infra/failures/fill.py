"""Runs in the API's container once data.sql has filled the tables. Prints who can book what, as
JSON: the last line."""

import asyncio
import json
import sys
from datetime import UTC, datetime

sys.path.insert(0, "/app")

from app import models_registry  # noqa: F401 - register every model with the mapper
from app.core.config import get_settings
from app.core.db import create_engine_from_settings, create_sessionmaker
from app.core.security import create_access_token
from app.integrations.search import search_context
from app.modules.users.models import UserRole
from sqlalchemy import text


async def main() -> None:
    settings = get_settings()
    engine = create_engine_from_settings(settings)
    sessions = create_sessionmaker(engine)
    index = search_context(settings, None, sessions, lambda: None).index
    while await index.compare(sessions, limit=500):
        pass

    async def rows(query: str) -> list:
        async with sessions() as session:
            return list(await session.execute(text(query)))

    async with sessions() as session:
        await session.execute(text("UPDATE provider_profiles SET online_payments = true"))
        # Far away, so that cancelling is free, and with room for every test.
        await session.execute(
            text("""UPDATE tour_dates SET capacity = 500
                WHERE starts_at > now() + interval '30 days'""")
        )
        await session.commit()

    now = datetime.now(UTC)

    def token(user: object, session: object, role: UserRole) -> str:
        return create_access_token(user, role, settings=settings, session_id=session, now=now)

    travelers = await rows("""
        SELECT u.id, s.id FROM users u JOIN auth_sessions s ON s.user_id = u.id
        WHERE u.role = 'traveler' AND NOT EXISTS (
          SELECT 1 FROM bookings b WHERE b.traveler_id = u.id)
        ORDER BY u.created_at DESC""")
    dates = await rows("""
        SELECT d.id, d.tour_id, p.user_id, s.id FROM tour_dates d
        JOIN tours t ON t.id = d.tour_id JOIN provider_profiles p ON p.id = t.provider_id
        JOIN auth_sessions s ON s.user_id = p.user_id
        WHERE t.status = 'published' AND d.starts_at > now() + interval '30 days'
        ORDER BY md5(d.id::text) LIMIT 100""")
    found = {
        "travelers": [token(user, session, UserRole.traveler) for user, session in travelers],
        "dates": [
            {
                "id": str(date),
                "tour": str(tour),
                "provider": token(user, session, UserRole.provider),
            }
            for date, tour, user, session in dates
        ],
    }
    print(json.dumps(found))
    await engine.dispose()


asyncio.run(main())
