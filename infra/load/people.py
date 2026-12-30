"""Runs in the API's container once the tables are full: gives every tour its entry for the search,
and prints what the visitors of the tests need to know, as JSON."""

import asyncio
import json
import sys
from datetime import UTC, datetime

sys.path.insert(0, "/app")

from sqlalchemy import text

from app import models_registry  # noqa: F401 - register every model with the mapper
from app.core.config import get_settings
from app.core.db import create_engine_from_settings, create_sessionmaker
from app.core.security import create_access_token
from app.integrations.search import search_context
from app.modules.users.models import UserRole

# Not through the AI: that would use up the day's allowance, which the visitors need.
VECTORS = """
    UPDATE search_entries SET embedding = (
      SELECT ('[' || string_agg(round((random() - .5)::numeric, 4)::text, ',') || ']')::halfvec
      FROM generate_series(1, 768) WHERE doc_id IS NOT NULL)
"""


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
        await session.execute(text(VECTORS))
        await session.execute(text("DELETE FROM search_usage"))
        await session.commit()

    bookers = await rows("""
        SELECT u.id, u.email, s.id FROM users u JOIN auth_sessions s ON s.user_id = u.id
        WHERE u.role = 'traveler' AND NOT EXISTS (
          SELECT 1 FROM bookings b WHERE b.traveler_id = u.id AND b.status = 'pending')
        ORDER BY u.created_at DESC LIMIT 3000""")
    dates = await rows("""
        SELECT d.id, d.tour_id FROM tour_dates d JOIN tours t ON t.id = d.tour_id
        WHERE t.status = 'published' AND d.starts_at > now() + interval '2 days'
          AND d.capacity - d.reserved_capacity > 2 AND d.capacity >= 12
        ORDER BY md5(d.id::text) LIMIT 4000""")
    wanted = await rows("""
        SELECT d.id, d.tour_id FROM tour_dates d JOIN tours t ON t.id = d.tour_id
        WHERE t.status = 'published' AND d.starts_at > now() + interval '30 days'
          AND d.capacity = d.reserved_capacity + 10 ORDER BY t.slug, d.starts_at LIMIT 1""")
    tours = await rows(
        "SELECT id FROM tours WHERE status = 'published' ORDER BY booking_count DESC"
    )
    places = await rows("SELECT slug FROM destinations ORDER BY slug")
    categories = await rows("SELECT slug FROM categories ORDER BY slug")
    now = datetime.now(UTC)
    print(
        json.dumps(
            {
                "travelers": [
                    {
                        "email": email,
                        "token": create_access_token(
                            user, UserRole.traveler, settings=settings, session_id=session, now=now
                        ),
                    }
                    for user, email, session in bookers
                ],
                "dates": [{"id": str(d), "tour": str(t)} for d, t in dates],
                "wanted": {"id": str(wanted[0][0]), "tour": str(wanted[0][1])},
                "tours": [str(row[0]) for row in tours],
                "destinations": [row[0] for row in places],
                "categories": [row[0] for row in categories],
            }
        )
    )
    await engine.dispose()


asyncio.run(main())
