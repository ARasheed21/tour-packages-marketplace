"""Create the platform admin from ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_NAME. Idempotent."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import os
import sys

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.modules.auth.repository import AuthRepository
from app.modules.users.models import User, UserRole


async def create_admin(
    session: AsyncSession, email: str, password: str, name: str
) -> tuple[User, bool]:
    """Return (user, created). Never changes an existing account. Raises ValueError on bad email."""
    try:
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid admin email: {exc}") from exc
    existing = await AuthRepository(session).get_user_by_email(email)
    if existing is not None:
        return existing, False
    user = User(
        name=name,
        email=email.lower(),
        password_hash=hash_password(password),
        role=UserRole.admin,
    )
    session.add(user)
    await session.commit()
    return user, True


async def _run() -> int:
    from app.core.config import get_settings
    from app.core.db import create_engine_from_settings, create_sessionmaker

    email, password = os.environ.get("ADMIN_EMAIL"), os.environ.get("ADMIN_PASSWORD")
    name = os.environ.get("ADMIN_NAME", "Platform Admin")
    if not email or not password or len(password) < 8:
        print("Set ADMIN_EMAIL and ADMIN_PASSWORD (8+ characters).", file=sys.stderr)
        return 2
    engine = create_engine_from_settings(get_settings())
    try:
        async with create_sessionmaker(engine)() as session:
            user, created = await create_admin(session, email, password, name)
    finally:
        await engine.dispose()
    print(("Created admin " if created else "Admin already exists: ") + user.email)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
