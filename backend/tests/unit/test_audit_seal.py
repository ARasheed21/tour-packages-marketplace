"""The bytes that are hashed. Every sealed entry depends on them: this vector must never change."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import UUID

from app.modules.audit.seal import canonical_json, chain_hash

ROW = SimpleNamespace(
    seq=42,
    id=UUID("01934f2a-7b00-7000-8000-000000000001"),
    # Cairo time, to show that it is written in UTC.
    created_at=datetime(2026, 12, 19, 20, 30, 5, 123456, tzinfo=timezone(timedelta(hours=2))),
    actor_id=UUID("01934f2a-7b00-7000-8000-0000000000aa"),
    actor_type="user",
    action="tour.rejected",
    entity_type="tour",
    entity_id=UUID("01934f2a-7b00-7000-8000-0000000000bb"),
    changes={"status": ["pending_review", "rejected"]},
    reason=None,
    note="Fotos fehlen — ölçü",
    metadata_={"travelers": 3, "ids": ["a", "b"]},
    request_id="req-1",
    source="tour-marketplace",
    # Not hashed: retention wipes them.
    ip_address="203.0.113.7",
    user_agent="Firefox",
)

CANONICAL = (
    '{"action":"tour.rejected","actor_id":"01934f2a-7b00-7000-8000-0000000000aa",'
    '"actor_type":"user","changes":{"status":["pending_review","rejected"]},'
    '"created_at":"2026-12-19T18:30:05.123456Z","entity_id":"01934f2a-7b00-7000-8000-0000000000bb",'
    '"entity_type":"tour","id":"01934f2a-7b00-7000-8000-000000000001",'
    '"metadata":{"ids":["a","b"],"travelers":3},"note":"Fotos fehlen — ölçü","reason":null,'
    '"request_id":"req-1","seq":42,"source":"tour-marketplace"}'
)


def test_the_canonical_form_never_changes() -> None:
    assert canonical_json(ROW) == CANONICAL.encode()


def test_the_first_hash_and_a_chained_one() -> None:
    assert chain_hash(None, ROW).hex() == (
        "39843d37ab84fd460b5e36ba2f3386f3d83969fd4aded15a720c258365067904"
    )
    assert chain_hash(bytes(32), ROW).hex() == (
        "85a7d9a6b735c89b514a18241dc88c9844a1fba2586473ce3eb1c63583fba0ef"
    )


def test_the_address_and_browser_are_left_out() -> None:
    wiped = SimpleNamespace(**(vars(ROW) | {"ip_address": None, "user_agent": None}))
    assert canonical_json(wiped) == canonical_json(ROW)


def test_the_same_instant_in_any_zone_is_the_same_entry() -> None:
    in_utc = SimpleNamespace(**(vars(ROW) | {"created_at": ROW.created_at.astimezone(UTC)}))
    assert canonical_json(in_utc) == canonical_json(ROW)
