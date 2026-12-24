"""Create the platform admin from ADMIN_EMAIL / ADMIN_PASSWORD / ADMIN_NAME. Idempotent.

An existing admin is left untouched unless `--reset-password` is passed, which sets the
password from ADMIN_PASSWORD, signs that admin out everywhere, disconnects Google and ends
reset codes that were not used."""

import sys as _sys
from pathlib import Path as _Path

_sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))  # allow `python scripts/x.py`

import asyncio
import os
import sys
from datetime import UTC, datetime

from email_validator import EmailNotValidError, validate_email
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.audit import AuditEntry
from app.core.security import hash_password
from app.modules.audit.service import record
from app.modules.auth.repository import AuthRepository
from app.modules.users.models import User, UserRole


def wants_reset(argv: list[str]) -> bool:
    return "--reset-password" in argv


async def create_admin(
    session: AsyncSession, email: str, password: str, name: str, *, reset_password: bool = False
) -> tuple[User, bool]:
    """Return (user, created). An existing account is changed only with reset_password, and only
    if it is an admin. Raises ValueError on a bad email or a non-admin account."""
    try:
        email = validate_email(email, check_deliverability=False).normalized
    except EmailNotValidError as exc:
        raise ValueError(f"Invalid admin email: {exc}") from exc
    repo = AuthRepository(session)
    existing = await repo.get_user_by_email(email)
    if existing is not None:
        if existing.role is not UserRole.admin:
            raise ValueError(f"{existing.email} exists but is not an admin; not changing it.")
        if reset_password:
            now = datetime.now(UTC)
            await repo.lock_user(existing.id)
            existing.password_hash = hash_password(password)
            await repo.use_reset_tokens(existing.id, now)
            await repo.revoke_all_for_user(existing.id, now)
            removed = await repo.remove_identities(existing.id)
            await record(
                session,
                AuditEntry(
                    actor_id=None,
                    action="user.password_reset",
                    entity_type="user",
                    entity_id=existing.id,
                    metadata={"by": "create_admin.py", "google_removed": bool(removed)},
                ),
            )
            await session.commit()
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
    settings = get_settings()
    if settings.hosted and password.startswith("change-me"):
        print("ADMIN_PASSWORD still has the example value.", file=sys.stderr)
        return 2
    engine = create_engine_from_settings(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            reset = wants_reset(sys.argv[1:])
            user, created = await create_admin(session, email, password, name, reset_password=reset)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    finally:
        await engine.dispose()
    if created:
        print(f"Created admin {user.email}")
    elif reset:
        print(f"Password reset for admin {user.email}")
    else:
        print(
            f"Admin {user.email} already exists; its password was NOT changed. "
            "Run again with --reset-password to set it from ADMIN_PASSWORD."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_run()))
