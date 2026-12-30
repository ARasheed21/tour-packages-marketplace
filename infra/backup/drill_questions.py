"""Ask the API on a restored copy what a visitor, a traveler and an admin would. Run by drill.sh.

It prints counts, never what the answers hold, also when something is wrong."""

import asyncio
import json
import sys
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Any

from app import models_registry  # noqa: F401 - register every model with the mapper
from app.core.config import get_settings
from app.core.db import create_engine_from_settings
from app.core.security import create_access_token
from app.modules.users.models import UserRole
from sqlalchemy import text

API = sys.argv[1] + "/api/v1"


class Wrong(Exception):
    """Something is not as it should be. The text is safe to print."""


def ask(path: str, token: str | None = None) -> dict[str, Any]:
    request = urllib.request.Request(API + path)  # noqa: S310 - always http://127.0.0.1
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    what = path.split("?")[0]
    what = "/".join("…" if len(part) == 36 else part for part in what.split("/"))
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:  # noqa: S310
            found: dict[str, Any] = json.load(answer)
    except Exception as exc:
        raise Wrong(f"GET {what}: {getattr(exc, 'code', type(exc).__name__)}") from None
    print(f"ok  GET {what}")
    return found


async def main() -> None:
    settings = get_settings()
    engine = create_engine_from_settings(settings)

    async def rows(query: str, **values: object) -> list[Any]:
        async with engine.begin() as connection:
            result = await connection.execute(text(query), values)
            return list(result) if result.returns_rows else []

    async def sign_in(user: uuid.UUID, version: int, role: UserRole) -> str:
        """A session in the throwaway database, because the restore has ended all of them."""
        session = uuid.uuid4()
        await rows(
            "INSERT INTO auth_sessions (id, user_id, auth_method, expires_at)"
            " VALUES (:id, :user, 'password', now() + interval '10 minutes')",
            id=session, user=user,
        )  # fmt: skip
        now = datetime.now(UTC)
        return create_access_token(
            user, role, version=version, settings=settings, session_id=session, now=now
        )

    try:
        tours = ask("/tours?limit=20")["items"]
        for tour in tours[:3]:
            if ask(f"/tours/{tour['id']}")["id"] != tour["id"]:
                raise Wrong("the page of a tour is another one's")

        booked = await rows("""
            SELECT b.id, b.status::text, b.traveler_id, u.token_version FROM bookings b
            JOIN users u ON u.id = b.traveler_id
            WHERE u.status = 'active' ORDER BY b.created_at DESC LIMIT 1""")
        for booking, status, traveler, version in booked:
            token = await sign_in(traveler, version, UserRole.traveler)
            if ask(f"/bookings/{booking}", token)["status"] != status:
                raise Wrong("a booking has another status than in the database")
            if not ask("/me/bookings", token)["items"]:
                raise Wrong("a traveler's list of bookings is empty")

        admins = await rows("""SELECT id, token_version FROM users
            WHERE role = 'admin' AND status = 'active' LIMIT 1""")
        for admin, version in admins:
            ask("/admin/bookings?limit=1", await sign_in(admin, version, UserRole.admin))

        [(users, bookings, payments)] = await rows("""SELECT (SELECT count(*) FROM users),
            (SELECT count(*) FROM bookings), (SELECT count(*) FROM payments)""")
        print(f"The copy has {users} users, {bookings} bookings, {payments} payments")
        if not (tours and booked and admins):
            raise Wrong("there is no tour, booking or admin to ask about")
    finally:
        await engine.dispose()


try:
    asyncio.run(main())
except Wrong as problem:
    sys.exit(f"The restored copy is not right: {problem}")
except Exception as unexpected:  # its text could quote a row
    sys.exit(f"The questions failed: {type(unexpected).__name__}")
