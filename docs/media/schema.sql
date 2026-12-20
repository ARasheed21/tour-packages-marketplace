-- The media table of the media service (docs/media/README.md), for a project that adopts it
-- without Alembic. Made with: pg_dump --schema-only --no-owner --no-privileges -t media

CREATE TABLE public.media (
    id uuid NOT NULL,
    owner_id uuid NOT NULL,
    purpose text NOT NULL,
    visibility text NOT NULL,
    status text NOT NULL,
    idempotency_key text,
    filename text,
    declared_type text NOT NULL,
    declared_size bigint,
    content_type text,
    size_bytes bigint,
    width integer,
    height integer,
    checksum_sha256 text,
    raw_key text,
    variants jsonb DEFAULT '{}'::jsonb NOT NULL,
    attached_type text,
    attached_id uuid,
    attached_at timestamp with time zone,
    attempts integer DEFAULT 0 NOT NULL,
    next_attempt_at timestamp with time zone,
    error_code text,
    expires_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_media_attached_together CHECK (((attached_type IS NULL) = (attached_id IS NULL))),
    CONSTRAINT ck_media_status_known CHECK ((status = ANY (ARRAY['pending'::text, 'uploaded'::text, 'processing'::text, 'ready'::text, 'failed'::text, 'deleted'::text]))),
    CONSTRAINT ck_media_visibility_known CHECK ((visibility = ANY (ARRAY['public'::text, 'private'::text])))
);

ALTER TABLE ONLY public.media
    ADD CONSTRAINT pk_media PRIMARY KEY (id);

ALTER TABLE ONLY public.media
    ADD CONSTRAINT uq_media_owner_id_idempotency_key UNIQUE (owner_id, idempotency_key);

CREATE INDEX ix_media_attached ON public.media USING btree (attached_type, attached_id);

CREATE INDEX ix_media_due ON public.media USING btree (next_attempt_at) WHERE (status = 'uploaded'::text);

CREATE INDEX ix_media_expires_at ON public.media USING btree (expires_at) WHERE (expires_at IS NOT NULL);

CREATE INDEX ix_media_owner_id_purpose ON public.media USING btree (owner_id, purpose);

CREATE INDEX ix_media_status_updated_at ON public.media USING btree (status, updated_at);

