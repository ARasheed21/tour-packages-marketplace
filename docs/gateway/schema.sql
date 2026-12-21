-- The tables the gateway package uses, for a fresh project (Postgres 14+).
-- In this repository they come from migrations/versions/0018_gateway.py.

-- Idempotency-Key replay (GW§6.8). One row per principal, scope and key.
CREATE TABLE idempotency_records (
    principal    varchar(80)  NOT NULL,
    scope        varchar(80)  NOT NULL,
    key          varchar(255) NOT NULL,
    request_hash varchar(64)  NOT NULL,
    state        varchar(10)  NOT NULL CHECK (state IN ('running', 'done')),
    status       smallint,
    body         jsonb,
    headers      jsonb,
    locked_until timestamptz,
    created_at   timestamptz  NOT NULL,
    expires_at   timestamptz  NOT NULL,
    PRIMARY KEY (principal, scope, key)
);
CREATE INDEX ix_idempotency_records_expires_at ON idempotency_records (expires_at);

-- The block list (GW§6.4). Your BlockListSource reads the active rows.
CREATE TABLE gateway_blocks (
    id         uuid PRIMARY KEY,
    network    cidr NOT NULL UNIQUE,
    reason     varchar(200) NOT NULL,
    created_by uuid,                       -- NULL: an automatic block
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz                 -- NULL: until removed
);

-- Rate-limit counts, only with the Postgres store (several instances).
CREATE UNLOGGED TABLE rate_limit_counters (
    key          text NOT NULL,
    window_start timestamptz NOT NULL,
    count        integer NOT NULL,
    expires_at   timestamptz NOT NULL,
    PRIMARY KEY (key, window_start)
);
CREATE INDEX ix_rate_limit_counters_expires_at ON rate_limit_counters (expires_at);
