"""cancellation policies CP1: policies, the copy on each booking, who cancelled and the penalty

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-22 14:00:00
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from uuid6 import uuid7

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_BOOKING_CHECKS = {
    "ck_bookings_cancelled_by_known": "cancelled_by IN ('traveler', 'provider', 'admin', 'system')",
    "ck_bookings_cancelled_by_when_cancelled": "cancelled_by IS NULL OR status = 'cancelled'",
    "ck_bookings_penalty_complete": "(penalty_percent IS NULL) = (penalty_amount IS NULL)",
    "ck_bookings_penalty_in_range": "penalty_percent BETWEEN 0 AND 100"
    " AND penalty_amount BETWEEN 0 AND total_price",
    "ck_bookings_penalty_when_due": "penalty_percent IS NULL OR status IN ('cancelled', 'no_show')",
}


def _create_tables() -> None:
    op.create_table(
        "cancellation_policies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("is_default", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_cancellation_policies"),
        sa.UniqueConstraint("name", name="uq_cancellation_policies_name"),
        sa.CheckConstraint(
            "is_active OR NOT is_default", name=op.f("ck_cancellation_policies_default_is_active")
        ),
    )
    op.create_index(
        "uq_cancellation_policies_default",
        "cancellation_policies",
        ["is_default"],
        unique=True,
        postgresql_where=sa.text("is_default"),
    )
    op.create_table(
        "cancellation_policy_rules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("policy_id", sa.Uuid(), nullable=False),
        sa.Column("min_hours_before", sa.SmallInteger(), nullable=False),
        sa.Column("penalty_percent", sa.SmallInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_cancellation_policy_rules"),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["cancellation_policies.id"],
            name="fk_cancellation_policy_rules_policy_id_cancellation_policies",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "min_hours_before BETWEEN 0 AND 2160",
            name=op.f("ck_cancellation_policy_rules_hours_in_range"),
        ),
        sa.CheckConstraint(
            "penalty_percent BETWEEN 0 AND 100",
            name=op.f("ck_cancellation_policy_rules_percent_in_range"),
        ),
    )
    op.create_index(
        "uq_cancellation_policy_rules_policy_id_min_hours_before",
        "cancellation_policy_rules",
        ["policy_id", "min_hours_before"],
        unique=True,
    )


def _flexible(conn: sa.Connection) -> dict[str, object]:
    """Create the policy that keeps today's rule, from the live setting. Its row stays in
    platform_settings, unused, so that going back finds it."""
    value = conn.execute(
        sa.text("SELECT value FROM platform_settings WHERE key = 'cancellation_cutoff_hours'")
    ).scalar_one_or_none()
    hours = 24 if value is None else int(value)
    if hours == 0:
        description = "Free cancellation until the start."
        rules = [(0, 0)]
    else:
        unit = "hour" if hours == 1 else "hours"
        description = (
            f"Free cancellation until {hours} {unit} before the start. After that, the full price."
        )
        rules = [(hours, 0), (0, 100)]
    policy_id = uuid7()
    conn.execute(
        sa.text(
            "INSERT INTO cancellation_policies (id, name, description, is_default)"
            " VALUES (:id, 'Flexible', :description, true)"
        ),
        {"id": policy_id, "description": description},
    )
    for min_hours, percent in rules:
        conn.execute(
            sa.text(
                "INSERT INTO cancellation_policy_rules"
                " (id, policy_id, min_hours_before, penalty_percent)"
                " VALUES (:id, :policy, :hours, :percent)"
            ),
            {"id": uuid7(), "policy": policy_id, "hours": min_hours, "percent": percent},
        )
    return {
        "policy_id": str(policy_id),
        "name": "Flexible",
        "description": description,
        "rules": [{"min_hours_before": h, "penalty_percent": p} for h, p in rules],
    }


def upgrade() -> None:
    _create_tables()
    # Nullable: the version before this one still writes tours and bookings while this one starts.
    op.add_column("tours", sa.Column("cancellation_policy_id", sa.Uuid()))
    op.create_foreign_key(
        "fk_tours_cancellation_policy_id_cancellation_policies",
        "tours",
        "cancellation_policies",
        ["cancellation_policy_id"],
        ["id"],
    )
    op.create_index("ix_tours_cancellation_policy_id", "tours", ["cancellation_policy_id"])
    op.add_column("bookings", sa.Column("cancellation_terms", postgresql.JSONB()))
    op.add_column(
        "bookings",
        sa.Column("free_cancellation", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.add_column("bookings", sa.Column("cancelled_by", sa.String(10)))
    op.add_column("bookings", sa.Column("penalty_percent", sa.SmallInteger()))
    op.add_column("bookings", sa.Column("penalty_amount", sa.Numeric(14, 2)))

    conn = op.get_bind()
    terms = _flexible(conn)
    tours = conn.execute(
        sa.text("UPDATE tours SET cancellation_policy_id = CAST(:id AS uuid)"),
        {"id": terms["policy_id"]},
    ).rowcount
    bookings = conn.execute(
        sa.text("""
            UPDATE bookings AS b SET cancellation_terms = CAST(:terms AS jsonb)
            FROM tour_dates AS d
            WHERE d.id = b.tour_date_id AND d.starts_at > now()
              AND b.status IN ('pending', 'accepted')
        """),
        {"terms": json.dumps(terms)},
    ).rowcount
    # Who cancelled, from the latest audit entry. Retention may have removed it: then nobody knows.
    cancelled = conn.execute(
        sa.text("""
            UPDATE bookings AS b
            SET cancelled_by = CASE
                WHEN a.actor_id IS NULL OR a.reason = 'traveler_suspended' THEN 'system'
                WHEN a.actor_id = b.traveler_id THEN 'traveler'
                WHEN u.role = 'admin' THEN 'admin' END
            FROM (
              SELECT DISTINCT ON (entity_id) entity_id, actor_id, reason
              FROM audit_events
              WHERE entity_type = 'booking' AND action = 'booking.cancelled'
              ORDER BY entity_id, created_at DESC, id DESC
            ) AS a
            LEFT JOIN users AS u ON u.id = a.actor_id
            WHERE b.status = 'cancelled' AND a.entity_id = b.id
        """)
    ).rowcount
    print(
        f"0022: {tours} tours and {bookings} open bookings got the Flexible policy, "
        f"{cancelled} old cancellations know who cancelled"
    )
    for name, condition in _BOOKING_CHECKS.items():
        op.create_check_constraint(op.f(name), "bookings", condition)


def downgrade() -> None:
    for name in _BOOKING_CHECKS:
        op.drop_constraint(op.f(name), "bookings", type_="check")
    for column in (
        "penalty_amount",
        "penalty_percent",
        "cancelled_by",
        "free_cancellation",
        "cancellation_terms",
    ):
        op.drop_column("bookings", column)
    op.drop_index("ix_tours_cancellation_policy_id", table_name="tours")
    op.drop_constraint(
        "fk_tours_cancellation_policy_id_cancellation_policies", "tours", type_="foreignkey"
    )
    op.drop_column("tours", "cancellation_policy_id")
    op.drop_table("cancellation_policy_rules")
    op.drop_table("cancellation_policies")
