"""audit service: a hash chain over the log (tamper evidence)

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-19 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing entries are numbered in the order they were written. The guard refuses the
    # numbering, so it is off for that one statement; this transaction holds the table.
    op.add_column("audit_events", sa.Column("seq", sa.BigInteger(), nullable=True))
    op.execute("ALTER TABLE audit_events DISABLE TRIGGER audit_events_no_update")
    op.execute("""
        UPDATE audit_events AS e SET seq = n.seq
        FROM (SELECT id, row_number() OVER (ORDER BY created_at, id) AS seq FROM audit_events) AS n
        WHERE e.id = n.id
    """)
    op.execute("ALTER TABLE audit_events ENABLE TRIGGER audit_events_no_update")
    op.alter_column("audit_events", "seq", nullable=False)
    # New entries go on from the last number. Values are never reused, even after a rollback.
    op.execute("""
        DO $$
        BEGIN
          EXECUTE format(
            'ALTER TABLE audit_events ALTER COLUMN seq ADD GENERATED ALWAYS AS IDENTITY '
            '(START WITH %s)',
            (SELECT COALESCE(max(seq), 0) + 1 FROM audit_events));
        END $$
    """)
    op.create_index("ix_audit_events_seq", "audit_events", ["seq"], unique=True)
    op.add_column("audit_events", sa.Column("hash", sa.LargeBinary(), nullable=True))

    op.create_table(
        "audit_chain",
        sa.Column("id", sa.SmallInteger(), nullable=False),
        sa.Column("head_seq", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("head_hash", sa.LargeBinary(), nullable=True),
        sa.Column("anchor_seq", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("anchor_hash", sa.LargeBinary(), nullable=True),
        sa.Column("sealed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("id = 1", name=op.f("ck_audit_chain_one_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_chain")),
    )
    op.execute("INSERT INTO audit_chain (id) VALUES (1)")


def downgrade() -> None:
    op.drop_table("audit_chain")
    op.drop_index("ix_audit_events_seq", table_name="audit_events")
    op.drop_column("audit_events", "hash")
    op.drop_column("audit_events", "seq")
