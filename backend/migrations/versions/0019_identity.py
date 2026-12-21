"""API gateway G2: sign-in sessions (backfilled), Google identities, API keys

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-21 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Spec GW§9. Kept here, not imported: a migration must not change when the code does.
ABSOLUTE_DAYS = 90


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("auth_method", sa.String(20), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "last_used_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("user_agent_summary", sa.String(60)),
        sa.Column("ip_prefix", sa.String(50)),
        sa.PrimaryKeyConstraint("id", name="pk_auth_sessions"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_auth_sessions_user_id_users", ondelete="CASCADE"
        ),
        sa.CheckConstraint(
            "auth_method IN ('password', 'google')", name="ck_auth_sessions_auth_method"
        ),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])

    # Every refresh family still in use becomes a session, so nobody is signed out. It began
    # with its oldest token and was last used with its newest. The absolute limit counts from
    # the beginning, but never ends a family sooner than its current token would.
    op.execute(f"""
        INSERT INTO auth_sessions (id, user_id, auth_method, created_at, last_used_at, expires_at)
        SELECT family_id, user_id, 'password', min(created_at), max(created_at),
               greatest(min(created_at) + interval '{ABSOLUTE_DAYS} days', max(expires_at))
        FROM refresh_tokens
        GROUP BY family_id, user_id
        HAVING bool_or(revoked_at IS NULL AND expires_at > now())
    """)

    op.create_table(
        "user_identities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("email_at_link", sa.String(320), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_user_identities"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_user_identities_user_id_users", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("provider", "subject", name="uq_user_identities_provider"),
        sa.UniqueConstraint("user_id", "provider", name="uq_user_identities_user_id"),
    )
    op.create_index("ix_user_identities_user_id", "user_identities", ["user_id"])

    op.create_table(
        "api_keys",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("prefix", sa.String(16), nullable=False),
        sa.Column("key_hash", sa.String(64), nullable=False),
        sa.Column("scopes", postgresql.ARRAY(sa.String(40)), nullable=False),
        sa.Column("owner_user_id", sa.Uuid()),
        sa.Column("rate_per_minute", sa.Integer()),
        sa.Column("created_by", sa.Uuid()),
        sa.Column("last_used_at", sa.DateTime(timezone=True)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name="pk_api_keys"),
        sa.UniqueConstraint("prefix", name="uq_api_keys_prefix"),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name="fk_api_keys_owner_user_id_users",
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_api_keys_created_by_users", ondelete="SET NULL"
        ),
    )

    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=True)
    op.add_column("users", sa.Column("email_verified_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    # Accounts made with Google keep existing, with a hash no password matches: "forgot
    # password" still lets their owners in.
    op.execute("UPDATE users SET password_hash = '!' WHERE password_hash IS NULL")
    op.drop_column("users", "email_verified_at")
    op.alter_column("users", "password_hash", existing_type=sa.String(255), nullable=False)
    op.drop_table("api_keys")
    op.drop_index("ix_user_identities_user_id", table_name="user_identities")
    op.drop_table("user_identities")
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
