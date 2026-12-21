"""booking fixes B3: no-show, automatic completion and the traveler's problem report

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-20 20:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS_CHECKS = {
    "ck_bookings_cancelled_has_date": "(status = 'cancelled') = (cancelled_at IS NOT NULL)",
    "ck_bookings_expired_has_reason": "(status = 'expired') = (expired_reason IS NOT NULL)",
}


def upgrade() -> None:
    # A new enum value can only be used once it is committed.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE booking_status ADD VALUE IF NOT EXISTS 'no_show'")

    op.add_column("bookings", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("bookings", sa.Column("completed_by", sa.String(10)))
    op.add_column("bookings", sa.Column("completion_held_at", sa.DateTime(timezone=True)))
    op.add_column("bookings", sa.Column("completion_hold_note", sa.Text()))

    # When and by whom each completed booking was completed: its latest booking.completed
    # audit entry, else (retention removed it) its last change, by the provider.
    conn = op.get_bind()
    from_audit = conn.execute(
        sa.text("""
            UPDATE bookings AS b
            SET completed_at = a.created_at,
                completed_by = CASE WHEN a.actor_id IS NULL THEN 'system'
                                    WHEN u.role = 'admin' THEN 'admin'
                                    ELSE 'provider' END
            FROM (
              SELECT DISTINCT ON (entity_id) entity_id, created_at, actor_id
              FROM audit_events
              WHERE entity_type = 'booking' AND action = 'booking.completed'
              ORDER BY entity_id, created_at DESC, id DESC
            ) AS a
            LEFT JOIN users AS u ON u.id = a.actor_id
            WHERE b.status = 'completed' AND a.entity_id = b.id
        """)
    ).rowcount
    fallback = conn.execute(
        sa.text("""
            UPDATE bookings SET completed_at = updated_at, completed_by = 'provider'
            WHERE status = 'completed' AND completed_at IS NULL
        """)
    ).rowcount
    print(
        f"0017: {from_audit + fallback} completed bookings got a completion time "
        f"({fallback} of them from their last change)"
    )

    op.create_check_constraint(
        op.f("ck_bookings_closed_has_date"),
        "bookings",
        "(status IN ('completed', 'no_show')) = (completed_at IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_bookings_completed_by_known"),
        "bookings",
        "completed_by IN ('provider', 'admin', 'system')",
    )
    op.create_index(
        "ix_bookings_accepted_tour_date",
        "bookings",
        ["tour_date_id"],
        postgresql_where=sa.text("status = 'accepted'"),
    )


def downgrade() -> None:
    op.drop_index("ix_bookings_accepted_tour_date", table_name="bookings")
    op.drop_constraint(op.f("ck_bookings_completed_by_known"), "bookings", type_="check")
    op.drop_constraint(op.f("ck_bookings_closed_has_date"), "bookings", type_="check")
    conn = op.get_bind()
    count = conn.execute(
        sa.text("UPDATE bookings SET status = 'accepted' WHERE status = 'no_show'")
    ).rowcount
    print(f"0017 down: {count} no-shows moved back to accepted")
    for column in ("completion_hold_note", "completion_held_at", "completed_by", "completed_at"):
        op.drop_column("bookings", column)

    # Postgres cannot drop an enum value: build the type again without it. What compares the
    # column with a value of the old type goes first and comes back after.
    for name in _STATUS_CHECKS:
        op.drop_constraint(op.f(name), "bookings", type_="check")
    op.execute("DROP INDEX ix_bookings_pending_created_at")
    op.execute("ALTER TYPE booking_status RENAME TO booking_status_old")
    op.execute(
        "CREATE TYPE booking_status AS ENUM"
        " ('pending', 'accepted', 'rejected', 'cancelled', 'completed', 'expired')"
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
    for name, condition in _STATUS_CHECKS.items():
        op.create_check_constraint(op.f(name), "bookings", condition)
