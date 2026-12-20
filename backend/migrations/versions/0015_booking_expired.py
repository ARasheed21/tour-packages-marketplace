"""booking fixes B1: unanswered requests are expired, not rejected

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-20 18:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from uuid6 import uuid7

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The note the expiry sweep wrote before B1, for requests whose audit entry retention removed.
_OLD_NOTE = "The provider did not answer within %"

_CHANGES = json.dumps({"status": ["rejected", "expired"]})


def upgrade() -> None:
    # A new enum value can only be used once it is committed.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE booking_status ADD VALUE IF NOT EXISTS 'expired'")

    op.add_column("bookings", sa.Column("expired_reason", sa.String(20), nullable=True))

    # Only the sweep's rejections: no actor, reason no_answer. A provider's or a suspension's
    # rejections stay as they are. Capacity is already released (rejected released it too).
    conn = op.get_bind()
    ids = (
        conn.execute(
            sa.text("""
                SELECT b.id FROM bookings AS b
                WHERE b.status = 'rejected'
                  AND (
                    EXISTS (
                      SELECT 1 FROM audit_events AS a
                      WHERE a.entity_type = 'booking' AND a.entity_id = b.id
                        AND a.action = 'booking.rejected' AND a.actor_id IS NULL
                        AND a.reason = 'no_answer'
                    )
                    OR b.provider_note LIKE :old_note
                  )
                ORDER BY b.created_at, b.id
            """),
            {"old_note": _OLD_NOTE},
        )
        .scalars()
        .all()
    )
    if ids:
        conn.execute(
            sa.text(
                "UPDATE bookings SET status = 'expired', expired_reason = 'no_answer'"
                " WHERE id = ANY(:ids)"
            ),
            {"ids": list(ids)},
        )
        # New entries, never edits: the audit log is append-only. The seal job chains them.
        conn.execute(
            sa.text("""
                INSERT INTO audit_events (id, actor_id, actor_type, action, entity_type,
                                          entity_id, changes, reason)
                VALUES (:id, NULL, 'system', 'booking.expired', 'booking', :entity,
                        CAST(:changes AS jsonb), 'migration_status_backfill')
            """),
            [{"id": uuid7(), "entity": booking_id, "changes": _CHANGES} for booking_id in ids],
        )
    print(f"0015: {len(ids)} unanswered requests moved from rejected to expired")

    op.create_check_constraint(
        op.f("ck_bookings_expired_has_reason"),
        "bookings",
        "(status = 'expired') = (expired_reason IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_bookings_expired_reason_known"),
        "bookings",
        "expired_reason IN ('no_answer', 'date_passed')",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_bookings_expired_reason_known"), "bookings", type_="check")
    op.drop_constraint(op.f("ck_bookings_expired_has_reason"), "bookings", type_="check")
    conn = op.get_bind()
    count = conn.execute(
        sa.text("UPDATE bookings SET status = 'rejected' WHERE status = 'expired'")
    ).rowcount
    print(f"0015 down: {count} expired requests moved back to rejected")
    op.drop_column("bookings", "expired_reason")

    # Postgres cannot drop an enum value: build the type again without it. What compares the
    # column with a value of the old type goes first and comes back after.
    op.drop_constraint(op.f("ck_bookings_cancelled_has_date"), "bookings", type_="check")
    op.execute("DROP INDEX ix_bookings_pending_created_at")
    op.execute("ALTER TYPE booking_status RENAME TO booking_status_old")
    op.execute(
        "CREATE TYPE booking_status AS ENUM"
        " ('pending', 'accepted', 'rejected', 'cancelled', 'completed')"
    )
    op.execute(
        "ALTER TABLE bookings ALTER COLUMN status TYPE booking_status"
        " USING status::text::booking_status"
    )
    op.execute("DROP TYPE booking_status_old")
    op.execute(
        "CREATE INDEX ix_bookings_pending_created_at ON bookings (created_at)"
        " WHERE status = 'pending'"
    )
    op.create_check_constraint(
        op.f("ck_bookings_cancelled_has_date"),
        "bookings",
        "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
    )
