"""audit service: one shape for changes, append-only

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-19 15:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The reasons the platform gave itself. Any other one was typed by an admin. A copy on purpose:
# a migration must not change when the app does.
CODES = "('no_answer', 'provider_suspended', 'traveler_suspended', 'provider_unavailable')"
# Their changes were already {field: [old, new]}, so here `status` is a field like any other.
PAIRS = "('category', 'destination', 'settings')"

GUARD = """
CREATE FUNCTION audit_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('audit.maintenance', true) = 'on' THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = 'insufficient_privilege';
END $$
"""


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("actor_type", sa.Text(), server_default=sa.text("'user'"), nullable=False),
    )
    op.add_column("audit_events", sa.Column("changes", postgresql.JSONB(), nullable=True))
    op.add_column("audit_events", sa.Column("reason", sa.Text(), nullable=True))
    op.add_column("audit_events", sa.Column("note", sa.Text(), nullable=True))
    op.add_column(
        "audit_events",
        sa.Column(
            "source", sa.Text(), server_default=sa.text("'tour-marketplace'"), nullable=False
        ),
    )
    op.add_column("audit_events", sa.Column("user_agent", sa.String(length=200), nullable=True))

    op.execute("UPDATE audit_events SET actor_type = 'system' WHERE actor_id IS NULL")
    op.create_check_constraint(
        op.f("ck_audit_events_actor_type_known"),
        "audit_events",
        "actor_type IN ('user', 'system', 'service')",
    )

    # 1. Catalog and settings: already the right shape, in the wrong place.
    op.execute("""
        UPDATE audit_events
        SET changes = metadata->'changes', metadata = metadata - 'changes'
        WHERE metadata ? 'changes'
    """)
    # 2. Status changes. A new booking has only `to`, so its old status is null.
    op.execute("""
        UPDATE audit_events
        SET changes = COALESCE(changes, '{}'::jsonb)
                || jsonb_build_object('status', jsonb_build_array(metadata->'from', metadata->'to')),
            metadata = metadata - 'from' - 'to'
        WHERE metadata ? 'to'
    """)
    # 3. Provider profiles: the names of the changed fields, and a rename in full.
    op.execute("""
        UPDATE audit_events
        SET changes = COALESCE(changes, '{}'::jsonb)
                || COALESCE(
                    (SELECT jsonb_object_agg(field, '["[hidden]", "[hidden]"]'::jsonb)
                     FROM jsonb_array_elements_text(metadata->'fields') AS field),
                    '{}'::jsonb)
                || CASE WHEN metadata ? 'business_name'
                    THEN jsonb_build_object('business_name', jsonb_build_array(
                        metadata->'business_name'->'from', metadata->'business_name'->'to'))
                    ELSE '{}'::jsonb END,
            metadata = metadata - 'fields' - 'business_name'
        WHERE metadata ? 'fields' OR metadata ? 'business_name'
    """)
    # 4. Reasons: a code, or the text an admin typed.
    op.execute(f"""
        UPDATE audit_events
        SET reason = CASE WHEN metadata->>'reason' IN {CODES} THEN metadata->>'reason' END,
            note = CASE WHEN metadata->>'reason' NOT IN {CODES} THEN metadata->>'reason' END,
            metadata = metadata - 'reason'
        WHERE metadata ? 'reason'
    """)
    # 5. Nothing left. The app also used to store "no metadata" as a JSON null.
    op.execute("""
        UPDATE audit_events SET metadata = NULL
        WHERE metadata IN ('{}'::jsonb, 'null'::jsonb)
    """)

    op.create_index("ix_audit_events_action_created", "audit_events", ["action", "created_at"])
    op.create_index(
        "ix_audit_events_ip_created",
        "audit_events",
        ["created_at"],
        postgresql_where=sa.text("ip_address IS NOT NULL"),
    )

    # Last, because it refuses the updates above.
    op.execute(GUARD)
    op.execute("""
        CREATE TRIGGER audit_events_no_update BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION audit_events_guard()
    """)
    op.execute("""
        CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION audit_events_guard()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER audit_events_no_update ON audit_events")
    op.execute("DROP FUNCTION audit_events_guard()")
    op.drop_index("ix_audit_events_ip_created", table_name="audit_events")
    op.drop_index("ix_audit_events_action_created", table_name="audit_events")

    op.execute("""
        UPDATE audit_events
        SET metadata = COALESCE(metadata, '{}'::jsonb)
            || jsonb_build_object('reason', COALESCE(note, reason))
        WHERE note IS NOT NULL OR reason IS NOT NULL
    """)
    op.execute("""
        UPDATE audit_events
        SET metadata = COALESCE(metadata, '{}'::jsonb)
                || jsonb_build_object('fields',
                    (SELECT jsonb_agg(field ORDER BY field) FROM jsonb_object_keys(changes) AS field))
                || CASE WHEN changes ? 'business_name'
                    THEN jsonb_build_object('business_name', jsonb_build_object(
                        'from', changes->'business_name'->0, 'to', changes->'business_name'->1))
                    ELSE '{}'::jsonb END,
            changes = NULL
        WHERE action = 'provider.profile_updated' AND changes IS NOT NULL
    """)
    op.execute(f"""
        UPDATE audit_events
        SET metadata = COALESCE(metadata, '{{}}'::jsonb) || jsonb_strip_nulls(jsonb_build_object(
                'from', changes->'status'->0, 'to', changes->'status'->1)),
            changes = NULLIF(changes - 'status', '{{}}'::jsonb)
        WHERE changes ? 'status' AND entity_type NOT IN {PAIRS}
    """)
    op.execute("""
        UPDATE audit_events
        SET metadata = COALESCE(metadata, '{}'::jsonb) || jsonb_build_object('changes', changes)
        WHERE changes IS NOT NULL
    """)

    op.drop_constraint(op.f("ck_audit_events_actor_type_known"), "audit_events")
    for column in ("user_agent", "source", "note", "reason", "changes", "actor_type"):
        op.drop_column("audit_events", column)
