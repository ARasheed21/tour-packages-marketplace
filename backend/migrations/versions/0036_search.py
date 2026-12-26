"""search: the index, the saved AI answers and the daily AI budget

New tables only, so the version before runs on while this one starts. It needs pgvector 0.7 or
later (halfvec). Neon has it, and its usual role may add it. Elsewhere a superuser runs
`CREATE EXTENSION vector` first.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-26 22:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql
from sqlalchemy.types import UserDefinedType

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class HalfVec(UserDefinedType):
    """As it was in this migration: app/search may change later."""

    def get_col_spec(self, **_: object) -> str:
        return "halfvec(768)"


def _now(name: str) -> sa.Column:
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _count(name: str) -> sa.Column:
    return sa.Column(name, sa.Integer(), server_default="0", nullable=False)


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "search_entries",
        sa.Column("collection", sa.String(40), nullable=False),
        sa.Column("model", sa.String(80), nullable=False),
        sa.Column("doc_id", sa.Text(), nullable=False),
        sa.Column("part", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("fingerprint", sa.CHAR(32), nullable=False),
        sa.Column("words", postgresql.TSVECTOR(), nullable=False),
        sa.Column("embedding", HalfVec(), nullable=True),
        _count("attempts"),
        _now("next_try_at"),
        sa.PrimaryKeyConstraint(
            "collection", "model", "doc_id", "part", name=op.f("pk_search_entries")
        ),
    )
    op.create_index("ix_search_entries_words", "search_entries", ["words"], postgresql_using="gin")
    op.create_index(
        "ix_search_entries_to_do",
        "search_entries",
        ["next_try_at"],
        postgresql_where=sa.text("embedding IS NULL"),
    )
    op.create_table(
        "search_answers",
        sa.Column("key", sa.CHAR(64), nullable=False),
        sa.Column("sentence", sa.String(200), nullable=False),
        sa.Column("reading", postgresql.JSONB(), nullable=True),
        sa.Column("embedding", HalfVec(), nullable=True),
        sa.Column("results", sa.Integer(), nullable=True),
        _count("hits"),
        _now("created_at"),
        _now("last_used_at"),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_search_answers")),
    )
    op.create_index("ix_search_answers_created_at", "search_answers", ["created_at"])
    op.create_table(
        "search_usage",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("neurons", sa.Numeric(10, 2), server_default="0", nullable=False),
        _count("searches"),
        _count("without_ai"),
        _count("found_nothing"),
        sa.PrimaryKeyConstraint("day", name=op.f("pk_search_usage")),
    )


def downgrade() -> None:
    # The extension stays: it may have been there before.
    op.drop_table("search_usage")
    op.drop_table("search_answers")
    op.drop_table("search_entries")
