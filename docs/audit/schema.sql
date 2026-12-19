-- The audit log for a fresh project: the table, its indexes and the append-only guard.
-- Made from pg_dump after migration 0012 (PostgreSQL 17). Change the default of `source`.

CREATE TABLE audit_events (
    id uuid NOT NULL,                                    -- UUIDv7: id order is time order
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    actor_id uuid,                                       -- null: the system
    actor_type text DEFAULT 'user' NOT NULL,
    action character varying(80) NOT NULL,               -- "<entity>.<past-tense verb>"
    entity_type character varying(40) NOT NULL,
    entity_id uuid,                                      -- null for singletons
    changes jsonb,                                       -- {"field": [old, new]}
    reason text,                                         -- a code
    note text,                                           -- an admin's typed reason
    metadata jsonb,                                      -- small, flat facts
    source text DEFAULT 'tour-marketplace' NOT NULL,     -- the application
    ip_address inet,                                     -- wiped by retention
    user_agent character varying(200),                   -- wiped by retention
    request_id character varying(80),
    seq bigint GENERATED ALWAYS AS IDENTITY NOT NULL,     -- write order, never reused
    hash bytea,                                          -- set by the seal job
    CONSTRAINT pk_audit_events PRIMARY KEY (id),
    CONSTRAINT ck_audit_events_actor_type_known
        CHECK (actor_type IN ('user', 'system', 'service'))
);

CREATE INDEX ix_audit_events_action_created ON audit_events (action, created_at);
CREATE INDEX ix_audit_events_actor_id ON audit_events (actor_id);
CREATE INDEX ix_audit_events_created_at ON audit_events (created_at);
CREATE INDEX ix_audit_events_entity ON audit_events (entity_type, entity_id);
CREATE INDEX ix_audit_events_ip_created ON audit_events (created_at)
    WHERE ip_address IS NOT NULL;
CREATE UNIQUE INDEX ix_audit_events_seq ON audit_events (seq);

-- How far the hash chain goes (head), and where it starts once retention deleted old entries.
CREATE TABLE audit_chain (
    id smallint NOT NULL,
    head_seq bigint DEFAULT 0 NOT NULL,
    head_hash bytea,
    anchor_seq bigint DEFAULT 0 NOT NULL,
    anchor_hash bytea,
    sealed_at timestamp with time zone,
    CONSTRAINT pk_audit_chain PRIMARY KEY (id),
    CONSTRAINT ck_audit_chain_one_row CHECK (id = 1)
);
INSERT INTO audit_chain (id) VALUES (1);

CREATE FUNCTION audit_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF current_setting('audit.maintenance', true) = 'on' THEN
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
  END IF;
  RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = 'insufficient_privilege';
END $$;

CREATE TRIGGER audit_events_no_update BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_guard();
CREATE TRIGGER audit_events_no_truncate BEFORE TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION audit_events_guard();
