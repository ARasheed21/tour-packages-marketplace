"""cancellation policies CP2: Moderate and Strict, and every tour for review has a policy

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-22 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from uuid6 import uuid7

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_REQUIRED_BEFORE = (
    "short_description",
    "description",
    "category_id",
    "destination_id",
    "duration_days",
    "price_per_person",
    "max_group_size",
    "meeting_point",
    "time_zone",
)
_REQUIRED_AFTER = (*_REQUIRED_BEFORE, "cancellation_policy_id")

# name, description, (hours before the start, penalty %)
_POLICIES = (
    (
        "Moderate",
        "Free cancellation until 7 days before the start. Then half the price until 24 hours"
        " before, and after that the full price.",
        ((168, 0), (24, 50), (0, 100)),
    ),
    (
        "Strict",
        "Free cancellation until 14 days before the start. Then half the price until 7 days"
        " before, and after that the full price.",
        ((336, 0), (168, 50), (0, 100)),
    ),
)


def _complete_for_review(columns: tuple[str, ...]) -> str:
    filled = " AND ".join(f"{column} IS NOT NULL" for column in columns)
    return f"status NOT IN ('pending_review', 'published') OR ({filled})"


def _require(columns: tuple[str, ...]) -> None:
    name = op.f("ck_tours_complete_for_review")
    op.drop_constraint(name, "tours", type_="check")
    op.create_check_constraint(name, "tours", _complete_for_review(columns))


def upgrade() -> None:
    conn = op.get_bind()
    for name, description, rules in _POLICIES:
        taken = conn.execute(
            sa.text("SELECT 1 FROM cancellation_policies WHERE lower(name) = lower(:name)"),
            {"name": name},
        ).first()
        if taken:
            continue
        policy_id = uuid7()
        conn.execute(
            sa.text(
                "INSERT INTO cancellation_policies (id, name, description)"
                " VALUES (:id, :name, :description)"
            ),
            {"id": policy_id, "name": name, "description": description},
        )
        for hours, percent in rules:
            conn.execute(
                sa.text(
                    "INSERT INTO cancellation_policy_rules"
                    " (id, policy_id, min_hours_before, penalty_percent)"
                    " VALUES (:id, :policy, :hours, :percent)"
                ),
                {"id": uuid7(), "policy": policy_id, "hours": hours, "percent": percent},
            )
    # What the version without policies wrote while 0022 was starting. The version after it
    # always sets both.
    tours = conn.execute(
        sa.text("""
            UPDATE tours SET cancellation_policy_id =
              (SELECT id FROM cancellation_policies WHERE is_default)
            WHERE cancellation_policy_id IS NULL
        """)
    ).rowcount
    bookings = conn.execute(
        sa.text("""
            UPDATE bookings AS b SET cancellation_terms = (
              SELECT jsonb_build_object(
                'policy_id', p.id, 'name', p.name, 'description', p.description,
                'rules', (
                  SELECT jsonb_agg(
                    jsonb_build_object('min_hours_before', r.min_hours_before,
                                       'penalty_percent', r.penalty_percent)
                    ORDER BY r.min_hours_before DESC)
                  FROM cancellation_policy_rules AS r WHERE r.policy_id = p.id))
              FROM cancellation_policies AS p WHERE p.is_default)
            FROM tour_dates AS d
            WHERE d.id = b.tour_date_id AND d.starts_at > now()
              AND b.status IN ('pending', 'accepted') AND b.cancellation_terms IS NULL
        """)
    ).rowcount
    print(f"0023: {tours} tours and {bookings} open bookings without a policy got the default")
    _require(_REQUIRED_AFTER)


def downgrade() -> None:
    _require(_REQUIRED_BEFORE)
    # A policy that a tour uses has to stay. The version before works with any policy.
    op.get_bind().execute(
        sa.text("""
            DELETE FROM cancellation_policies AS p
            WHERE p.name IN ('Moderate', 'Strict') AND NOT p.is_default
              AND NOT EXISTS (SELECT 1 FROM tours AS t WHERE t.cancellation_policy_id = p.id)
        """)
    )
