"""Migration 0011 turns every old shape of an audit event into the new columns, and back."""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.conftest import BACKEND_DIR

ACTOR = uuid4()
OLD_KEYS = ("from", "to", "reason", "changes", "fields", "business_name")
HIDDEN = ["[hidden]", "[hidden]"]


def _row(
    action: str, old: dict[str, Any] | None, /, *, actor: UUID | None = ACTOR, **new: Any
) -> tuple[str, UUID | None, dict[str, Any] | None, dict[str, Any]]:
    expected = {"changes": None, "reason": None, "note": None, "metadata": None} | new
    return action, actor, old, expected


# name: (action, actor, old metadata, what the new columns must hold)
ROWS = {
    "catalog": _row(
        "category.updated",
        {"changes": {"status": ["active", "inactive"], "name": ["Sea", "Beach"]}},
        changes={"status": ["active", "inactive"], "name": ["Sea", "Beach"]},
    ),
    "settings": _row(
        "settings.updated",
        {"changes": {"max_images_per_tour": [10, 12]}},
        changes={"max_images_per_tour": [10, 12]},
    ),
    "status": _row(
        "tour.approved",
        {"from": "pending_review", "to": "published"},
        changes={"status": ["pending_review", "published"]},
    ),
    "created": _row(
        "booking.created",
        {"to": "pending", "travelers": 3},
        changes={"status": [None, "pending"]},
        metadata={"travelers": 3},
    ),
    "code": _row(
        "booking.rejected",
        {"from": "pending", "to": "rejected", "reason": "no_answer"},
        actor=None,
        changes={"status": ["pending", "rejected"]},
        reason="no_answer",
    ),
    "typed": _row(
        "user.suspended",
        {"from": "active", "to": "suspended", "reason": "Fake bookings: 3 reports"},
        changes={"status": ["active", "suspended"]},
        note="Fake bookings: 3 reports",
    ),
    "closed": _row(
        "provider.suspended",
        {"from": "approved", "to": "suspended", "unpublished_tour_ids": ["a"]},
        changes={"status": ["approved", "suspended"]},
        metadata={"unpublished_tour_ids": ["a"]},
    ),
    "renamed": _row(
        "provider.profile_updated",
        {"fields": ["business_name", "phone"], "business_name": {"from": "Nile", "to": "Sea"}},
        changes={"business_name": ["Nile", "Sea"], "phone": HIDDEN},
    ),
    "profile": _row(
        "provider.profile_updated",
        {"fields": ["contact_email", "phone"]},
        changes={"contact_email": HIDDEN, "phone": HIDDEN},
    ),
    "plain": _row(
        "announcement.published", {"audience": "travelers"}, metadata={"audience": "travelers"}
    ),
    "nothing": _row("user.logged_in", None),
}


async def _migrate(engine: AsyncEngine, direction: str, revision: str) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.attributes["database_url"] = engine.url.render_as_string(hide_password=False)
    cfg.attributes["configure_logger"] = False
    await engine.dispose()  # the pool's connections remember the old columns
    await asyncio.to_thread(getattr(command, direction), cfg, revision)


@pytest.fixture
async def before_0011(engine: AsyncEngine) -> AsyncIterator[dict[str, UUID]]:
    """The database as 0010 left it, with one audit event of each shape."""
    await _migrate(engine, "downgrade", "0010")
    ids = {name: uuid4() for name in ROWS}
    try:
        async with engine.begin() as conn:
            for name, (action, actor, metadata, _) in ROWS.items():
                kind = action.split(".")[0]
                await conn.execute(
                    text(
                        "INSERT INTO audit_events (id, actor_id, action, entity_type, entity_id,"
                        " metadata, ip_address) VALUES (:id, :actor, :action, :kind, :entity,"
                        " CAST(:metadata AS jsonb), '203.0.113.7')"
                    ),
                    {
                        "id": ids[name],
                        "actor": actor,
                        "action": action,
                        "kind": kind,
                        "entity": None if kind == "settings" else uuid4(),
                        "metadata": json.dumps(metadata),  # "null" for None, as the ORM wrote it
                    },
                )
        yield ids
    finally:
        await _migrate(engine, "downgrade", "0010")
        async with engine.begin() as conn:
            await conn.execute(text("DELETE FROM audit_events"))
        await _migrate(engine, "upgrade", "head")


async def _rows(engine: AsyncEngine, columns: str) -> dict[UUID, dict[str, Any]]:
    stmt = text(f"SELECT id, {columns} FROM audit_events").columns(changes=JSONB, metadata=JSONB)
    async with engine.connect() as conn:
        return {row["id"]: dict(row) for row in (await conn.execute(stmt)).mappings()}


async def test_every_old_shape_there_and_back(
    engine: AsyncEngine, before_0011: dict[str, UUID]
) -> None:
    await _migrate(engine, "upgrade", "0011")
    rows = await _rows(
        engine, "actor_type, changes, reason, note, metadata, source, user_agent, host(ip_address)"
    )
    assert len(rows) == len(ROWS)
    for name, (_, actor, _, expected) in ROWS.items():
        row = rows[before_0011[name]]
        assert {key: row[key] for key in expected} == expected, name
        assert row["actor_type"] == ("user" if actor else "system"), name
        assert (row["source"], row["user_agent"]) == ("tour-marketplace", None)
        assert row["host"] == "203.0.113.7"
        assert not set(row["metadata"] or {}) & set(OLD_KEYS), name

    await _migrate(engine, "downgrade", "0010")
    rows = await _rows(engine, "metadata")
    for name, (_, _, metadata, _) in ROWS.items():
        assert rows[before_0011[name]]["metadata"] == metadata, name


async def test_an_unknown_actor_type_is_refused(engine: AsyncEngine) -> None:
    async with engine.connect() as conn:
        with pytest.raises(Exception, match="ck_audit_events_actor_type_known"):
            await conn.execute(
                text(
                    "INSERT INTO audit_events (id, action, entity_type, actor_type)"
                    " VALUES (gen_random_uuid(), 'a.b', 'a', 'robot')"
                )
            )
