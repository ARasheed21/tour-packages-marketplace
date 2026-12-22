-- The analytics service for a fresh project: its tables and indexes.
-- The same as migrations 0020 and 0021 (backend/tests/integration/test_analytics_module.py compares them).

-- Raw events. Deleted after 90 days, once their day's totals are final.
CREATE TABLE analytics_events (
    id uuid NOT NULL,                               -- the browser's, so that it may retry
    day date NOT NULL,                              -- UTC, of occurred_at
    name character varying(40) NOT NULL,
    occurred_at timestamp with time zone NOT NULL,
    source character varying(6) NOT NULL,           -- web or server
    visit bytea,                                    -- one browser on one day; null: server
    owner_id uuid,
    subject_id uuid,
    country character(2),
    device character varying(10),                   -- phone, tablet, computer, other
    channel character varying(10),                  -- direct, search, social, other
    props jsonb DEFAULT '{}' NOT NULL,
    CONSTRAINT pk_analytics_events PRIMARY KEY (id)
);
CREATE INDEX ix_analytics_events_day_name ON analytics_events (day, name);

-- Daily totals.
CREATE TABLE analytics_rollups (
    day date NOT NULL,
    rollup character varying(40) NOT NULL,          -- the total's name in the configuration
    event character varying(40) NOT NULL,
    key bytea NOT NULL,                             -- hash of the owner, subject and dims
    owner_id uuid,
    subject_id uuid,
    dims jsonb DEFAULT '{}' NOT NULL,
    events integer NOT NULL,
    visits integer NOT NULL,
    value numeric(16,2),                            -- only with a currency in dims
    CONSTRAINT pk_analytics_rollups PRIMARY KEY (day, rollup, event, key)
);
CREATE INDEX ix_analytics_rollups_owner ON analytics_rollups (rollup, owner_id, day);
CREATE INDEX ix_analytics_rollups_subject ON analytics_rollups (rollup, subject_id, day);

-- What was on offer from when to when. Without valid_to: now.
CREATE TABLE analytics_history (
    id uuid NOT NULL,
    kind character varying(40) NOT NULL,
    subject_id uuid NOT NULL,
    item_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    values jsonb NOT NULL,
    valid_from timestamp with time zone NOT NULL,
    valid_to timestamp with time zone,
    CONSTRAINT pk_analytics_history PRIMARY KEY (id)
);
CREATE UNIQUE INDEX uq_analytics_history_current ON analytics_history (kind, item_id)
    WHERE valid_to IS NULL;
CREATE INDEX ix_analytics_history_subject ON analytics_history (kind, subject_id, valid_from);

-- How far each day's totals are.
CREATE TABLE analytics_days (
    day date NOT NULL,
    rolled_at timestamp with time zone NOT NULL,
    closed_at timestamp with time zone,             -- final from then on
    purged_at timestamp with time zone,             -- its raw events are gone
    events integer NOT NULL,
    CONSTRAINT pk_analytics_days PRIMARY KEY (day)
);

-- The secret of each day's visit codes. Deleted soon after the day ends.
CREATE TABLE analytics_salts (
    day date NOT NULL,
    salt bytea NOT NULL,
    CONSTRAINT pk_analytics_salts PRIMARY KEY (day)
);

-- Where a history comparison that hit its limit goes on.
CREATE TABLE analytics_cursors (
    kind character varying(40) NOT NULL,
    after uuid NOT NULL,
    CONSTRAINT pk_analytics_cursors PRIMARY KEY (kind)
);

-- How many events were not stored, by the day they arrived and the reason.
CREATE TABLE analytics_drops (
    day date NOT NULL,
    source character varying(6) NOT NULL,
    reason character varying(20) NOT NULL,
    events integer NOT NULL,
    CONSTRAINT pk_analytics_drops PRIMARY KEY (day, source, reason)
);
