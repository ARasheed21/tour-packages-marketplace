# Media / File Service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the tour-photo upload code into a reusable media service: a contract, purposes as configuration, presigned direct uploads into a private quarantine bucket, worker processing into WebP variants on the public bucket, our own lifecycle and cleanup, quotas, private files, and an admin usage view. Existing tour photos migrate in place with no file moves, and the current website keeps working through M1.

**Architecture:** The client creates an upload (`POST /media/uploads`), sends the file straight to Neon's private bucket with a presigned POST, then calls `complete`. The `MediaProcess` worker step checks the content with Pillow, writes `thumb`/`medium`/`large` WebP to the public bucket and deletes the raw file. Features keep a `media_id` and call `media.api.attach()` in their own transaction. `app/modules/media` imports only `app.core` and `app.contracts`; private-read rules come through a `MediaAccess` port implemented in `app/integrations/media.py`. Cleanup runs in the 2-hourly tick.

**Tech stack:** As before. **No new backend or frontend dependency** (Pillow, boto3, moto already present).

**Spec:** `docs/superpowers/specs/2026-12-20-media-service-design.md` (cited as M§n).

## Global Constraints

- All earlier Global Constraints still apply (layers, error envelope, `RequestModel`, keyset pagination, UTC, lock order, no personal data in logs, audit in the same transaction).
- `app/modules/media/**` imports only `app.core.*`, `app.contracts.*` and itself. Other modules import only `app.modules.media.api`. `app/contracts/media.py` imports only stdlib and pydantic. Enforced from Task M1.2.
- Nothing a user uploaded is ever written to the public bucket unprocessed. Raw files live under `raw/` in the private bucket only. A test asserts the public store never receives a key outside `m/` (and legacy `tours/`).
- Decoding stays one at a time per process (the existing `_worker` executor). The worker claims at most 2 items per pass.
- Batch limits: `media_cleanup` 200 items per tick, `media_backfill` 20, `media_reconcile` 1000 keys.
- Presigned upload links expire in 10 min, private GET links in 10 min. Pending items expire after 1 h, ready unattached items after the purpose's TTL (24 h).
- New settings: `S3_PRIVATE_BUCKET` (required when `S3_BUCKET` is set, from M1 merge), `MEDIA_UPLOAD_MODE` = `direct` | `proxy` (default `direct` with S3, always `proxy` with local disk), `MEDIA_LOCAL_PRIVATE_ROOT` = `uploads-private`. Local dev keeps working with no bucket.
- One PR per phase (M1, M2), branch `feat/media-mN`, CI green, Claude merges after Ahmed's go on a card, then **stop for Ahmed to test**.
- Every route change: `scripts/access_matrix.py`, `docs/openapi.json` (`scripts/export_openapi.py`), `docs/authorization-matrix.md` and `docs/error-catalog.md` (`scripts/export_docs.py`), and `frontend/src/api/schema.d.ts` regenerated.
- Work runs on Ahmed's PC through Remote Control (`C:\Ahmed\Projects\Tour Packages Marketplace`, local Postgres 17 on port 5433), or in the cloud container with apt Postgres on 5433 and a git bundle handed over (as for audit A2). C: is nearly full: no new caches or installs; clean `.pytest_cache`, `uploads*/` and build output when done.

## Review Focus

1. **Neon behaviour** (Task M1.1): POST policy size range enforced, CORS, second bucket, `Cache-Control` stored. Any "no" switches to the fallback written in that task before more code depends on it.
2. **Migration backfill** (Task M1.4): every `tour_images` row gets exactly one `media` row with the right owner (`provider_profiles.user_id`), and downgrade restores the old state. Run on a copy of production data locally.
3. **Race: attach vs cleanup** (Task M1.7): cleanup must not delete an item a request is attaching. Both lock the media row (`FOR UPDATE`, cleanup with `SKIP LOCKED`), and attach clears `expires_at`.
4. **Files vs rows:** every path that deletes a row deletes its files first or leaves the row for the next tick; a crash never leaves a file with no row for more than one cleanup cycle.
5. **Old multipart path** (Task M1.8) behaves exactly like today for the current website (same limits, errors and response, plus new fields).

---

## File Structure

```text
backend/app/contracts/media.py                 NEW  MediaStatus, Visibility, VariantSpec, PurposeSpec, MediaView
backend/app/media_config.py                    NEW  PURPOSES (M§6 table)
backend/app/core/storage.py                    CHANGED  get, head, presign_post, presign_get; content_type/cache/disposition on save; private store
backend/app/core/images.py                     CHANGED  make_variants(), probe()
backend/app/core/config.py                     CHANGED  new settings + validation
backend/app/core/middleware.py                 CHANGED  body limit for /media/{id}/content
backend/app/core/rate_limit.py                 CHANGED  MEDIA_UPLOAD 30/min
backend/app/modules/media/
    __init__.py, models.py, schemas.py, repository.py
    service.py      create_upload, receive, complete, attach, detach, delete, view
    processing.py   MediaProcess (worker Step)
    lifecycle.py    cleanup(); M2: backfill(), reconcile()
    router.py       /media/*, /admin/media/*
    api.py          public facade for other modules
    ports.py        MediaAccess protocol
backend/app/integrations/media.py              NEW  MarketplaceMediaAccess
backend/app/main.py                            CHANGED  private store, MediaProcess in the worker, routers
backend/app/modules/jobs/router.py             CHANGED  Job("media_cleanup"); M2 media_backfill, media_reconcile
backend/app/modules/tours/{images,router,schemas,service,models}.py  CHANGED  media_id, attach/detach, urls
backend/migrations/versions/0013_media.py      NEW
backend/migrations/versions/0014_drop_storage_key.py  NEW (M2)
backend/tests/unit/test_media_*.py, tests/integration/test_media_*.py, tests/security/test_media_files.py  NEW
backend/tests/contract/test_boundaries.py      CHANGED
docs/media/README.md, docs/media/schema.sql    NEW  reuse kit
docs/runbooks/deploy.md, docs/threat-model.md  CHANGED
frontend/src/features/media/*                  NEW (M2)  uploadMedia, MediaImage, api
frontend/src/features/provider/tours/TourPhotos.tsx, features/tours/components/TourPhoto.tsx  CHANGED (M2)
frontend/src/features/admin/media/*            NEW (M2)
```

---

## Phase M1: media service core (PR `feat/media-m1`)

### Task M1.1: check Neon (spike, no app code)

- [ ] With Ahmed: create bucket `media-private` (access `private`, Frankfurt) in the same Neon project; confirm the existing Storage key works on it. Add a CORS rule on `media-private`: `POST` and `PUT` from the production `SITE_URL` and `http://localhost:5173`, headers `*`, max age 3600.
- [ ] Script `scripts/check_object_storage.py` (kept, useful for the reuse kit): presigned POST with `content-length-range [1, 1024]` → 1 KB upload succeeds, 2 KB upload refused; HEAD returns size and content type; `put_object` with `CacheControl` then GET returns that header from the public bucket URL; presigned GET on the private bucket works and plain GET is refused; `OPTIONS` preflight from the site origin passes.
- [ ] Write the results into the PR description. **Fallbacks:** size range not enforced → presigned PUT with signed `Content-Length` (`ContentLength` in params) and rely on HEAD in complete; `Cache-Control` not kept → note it, no code change; second bucket refused → one private bucket with public variants under a separate project bucket (ask Ahmed).

### Task M1.2: contract, purposes, boundary

**Files:** `app/contracts/media.py`, `app/media_config.py`, `tests/unit/test_media_contract.py`, `tests/contract/test_boundaries.py`.
- [ ] Contract per M§6. `PurposeSpec` validators: image purposes need ≥1 variant, documents none; `content_types` ⊆ known set (`image/jpeg`, `image/png`, `image/webp`, `application/pdf`); variant names unique.
- [ ] `PURPOSES` for the five purposes in M§6.
- [ ] Boundary test: `app/modules/media` imports only `app.core`, `app.contracts`, itself; any `app.modules.media.*` import outside the module must be `app.modules.media.api`.
- [ ] Commit: `feat(media): contract and purposes`.

### Task M1.3: storage and image helpers

**Files:** `core/storage.py`, `core/images.py`, `core/config.py`, `tests/unit/test_storage*.py`, `tests/unit/test_images*.py`.
- [ ] `Storage` protocol adds `get(key, max_bytes) -> bytes`, `head(key) -> ObjectInfo | None` (size, content type), `presign_post(key, content_type, max_bytes, expires) -> PresignedUpload`, `presign_get(key, expires, filename=None) -> str`; `save()` takes `content_type`, `cache_control`, `content_disposition`.
- [ ] `S3Storage` implements them with boto3 (`generate_presigned_post` with `Conditions=[["content-length-range", 1, max], {"Content-Type": ct}]`). `LocalStorage` implements head/get; its presign methods raise `NotImplementedError` (proxy mode is used locally), `presign_get` returns a signed `/media-private/...` URL served by a small route that checks an HMAC + expiry (dev only).
- [ ] `create_stores(settings) -> (public, private)`; `app.state.storage` stays the public one, `app.state.private_storage` added. Settings validation: `S3_BUCKET` requires `S3_PRIVATE_BUCKET`.
- [ ] `images.probe(data) -> (format, width, height)` and `images.make_variants(data, specs) -> dict[name, (bytes, w, h)]`: one decode, orientation fixed, then each size from the largest down, never upscaling; `square` crops centre. Reuses the existing limits and error mapping (`UNSUPPORTED_CONTENT`, `TOO_MANY_PIXELS`, `CORRUPT` as codes for the item).
- [ ] Tests with moto (presigned POST accepted/refused by size through `httpx` to moto server mode or `moto`'s in-process mock), variant sizes, square crop, metadata removed.
- [ ] Commit: `feat(storage): private store, presigned uploads, variants`.

### Task M1.4: migration 0013 with backfill

- [ ] Table `media` per M§7, indexes, `tour_images.media_id` (nullable → backfill → `NOT NULL`, unique, FK `ON DELETE RESTRICT`).
- [ ] Backfill in SQL: one `media` row per `tour_images` row, owner via `tours.provider_id → provider_profiles.user_id`, `variants = jsonb_build_object('large', jsonb_build_object('key', storage_key))`, `status='ready'`, `attached_type='tour'`, `attached_id=tour_id`, `attached_at=tour_images.created_at`, `id = gen uuid` (uuid7 from Python in a loop is fine; there are few rows).
- [ ] Downgrade: drop the column and the table.
- [ ] `tests/integration/test_media_migration.py`: up with tours and images, check counts and owners; down; up again.
- [ ] Run on a copy of production data locally (`pg_dump` from Neon → local 5433). Record row counts in the PR.
- [ ] Commit: `feat(media): media table and backfill`.

### Task M1.5: service and API

**Files:** `modules/media/{models,schemas,repository,service,router,api,ports}.py`, `integrations/media.py`, `main.py`, `core/middleware.py`, `core/rate_limit.py`, tests.
- [ ] `create_upload(owner, purpose, filename, content_type, size_bytes, idem_key)`: purpose allowed for the caller's role (`tour_photo` approved providers; `provider_logo` providers; `avatar`, `review_photo` any user; `document` providers), type in allowlist, size ≤ max, quota (`sum(size_bytes)` of the owner's non-deleted items of this purpose + declared size). Same `(owner, idem_key)` within 1 h returns the stored answer with a fresh presign. Direct → presigned POST to `raw/{id}`; proxy → `url = /api/v1/media/{id}/content`.
- [ ] `receive(id, owner, body)` (proxy): length ≤ max, save to private store, then `complete`.
- [ ] `complete(id, owner)`: `FOR UPDATE`; if already past `pending`, return the view. HEAD raw: missing → `MEDIA_NOT_UPLOADED`; size > max or ≠ declared → delete raw, `MEDIA_SIZE_MISMATCH`. Set `uploaded`, `next_attempt_at=now`, commit (outbox wakeup fires on commit — reuse `install_wakeup` or call the event directly).
- [ ] `view(id, viewer)`: owner, admin, or `MediaAccess.can_read`; URLs from variants (public store `url()`, private `presign_get`).
- [ ] `api.py`: `attach(session, media_id, owner_id, purpose, target)`, `detach(session, media_id)`, `views(session, ids) -> dict[id, MediaView]` (one query, for lists like tour cards), `delete_owned(...)`. No commit inside; the caller commits.
- [ ] Routes per M§8 (user routes); admin routes in M2. Error codes added to `core/error_catalog.py`. Middleware body limit for `PUT /api/v1/media/{id}/content` = 10 MB + 64 KB. Rate limit `MEDIA_UPLOAD` 30/min per user on `POST /media/uploads`.
- [ ] Tests: each route's happy path and each error code; idempotency; wrong owner → 404; quota; access matrix updated.
- [ ] Commit: `feat(media): upload, complete, view API`.

### Task M1.6: processing step

- [ ] `processing.MediaProcess` (Step protocol): claim ≤2 due `uploaded` rows `FOR UPDATE SKIP LOCKED` → `processing`, commit; for each: `get` raw (max bytes) → images: `make_variants` in the executor; PDF: `%PDF-` check → save results to the right store with `immutable` cache (documents with `Content-Disposition: attachment; filename=...`) → one transaction to set fields and `ready` (+ `expires_at` if unattached) → delete raw.
- [ ] Content error → `failed` + `error_code`, raw deleted. Storage error → `uploaded` with `backoff_delay(attempts)`; attempt 3 → `failed` `STORAGE_ERROR`. Returns `StepResult(done, next_due)`.
- [ ] Added to the worker in `main.py` after `DeliveryStep`. Metrics: `media_processed_total{result}`, processing seconds histogram.
- [ ] Tests: happy path (variants exist in the moto public bucket, raw gone, sizes right, GPS EXIF gone), bad bytes, too many pixels, storage error retry then fail, two workers never take the same row.
- [ ] Commit: `feat(media): processing worker step`.

### Task M1.7: cleanup job

- [ ] `lifecycle.cleanup(sessions, now, limit=200)`: rows `FOR UPDATE SKIP LOCKED` that are pending past `expires_at`, ready unattached past `expires_at`, failed older than 24 h, or `deleted`; delete their files (raw and variants; skip legacy `tours/` keys only if still referenced elsewhere — they aren't), then rows. Reset `processing` older than 10 min to `uploaded`. Returns counts `{"media_deleted": n, "media_reset": m}`.
- [ ] `attach()` clears `expires_at` under the row lock; test that cleanup skips a locked row.
- [ ] `Job("media_cleanup")` in `jobs/router.py` after `audit_seal`.
- [ ] Commit: `feat(media): cleanup job`.

### Task M1.8: tour photos on media

- [ ] `POST /provider/tours/{id}/images`: JSON `{media_id, alt_text}` → editable + room checks under the tour lock → `media.api.attach(..., purpose="tour_photo", target=("tour", id))` → `TourImage(media_id=..., storage_key=<large key>)`. Multipart (old website) → create + receive + process inline (`MediaProcess.process_one`) + attach, same 413/415/422 errors as today. Content type of the request picks the path; both documented in OpenAPI.
- [ ] Delete photo and delete tour → `media.api.detach()` (marks for cleanup) instead of deleting files directly. `delete_files` stays in core for other uses.
- [ ] `TourImageOut`: add `media_id`, `urls` (from `media.api.views` batched for the whole tour/list); keep `url` = large.
- [ ] All existing tour image tests pass unchanged; new tests for the JSON path and `urls`.
- [ ] Commit: `feat(tours): photos are media items`.

### Task M1.9: docs and deploy steps

- [ ] `docs/runbooks/deploy.md`: the private bucket, CORS rule, `S3_PRIVATE_BUCKET`, `MEDIA_UPLOAD_MODE`. `docs/threat-model.md` media section (M§10). `docs/media/README.md` first draft. Spec and plan copied to `docs/superpowers/{specs,plans}/`.
- [ ] Regenerate OpenAPI, matrices, error catalog, `schema.d.ts`.
- [ ] **Before merge, Ahmed:** creates `media-private` + CORS (done in M1.1), sets Railway `S3_PRIVATE_BUCKET=media-private`. (`MEDIA_UPLOAD_MODE` defaults correctly.)
- [ ] PR `feat/media-m1`, CI green, Ahmed's go on a card, merge, check `/ready` and a real upload through the live API docs. **Stop for Ahmed to test.**

**Definition of done, M1**

1. Every M1 box checked; CI green (backend tests, lint, mypy, contract tests, frontend tests and build).
2. M1.1 results recorded, any fallback applied.
3. Boundary test passes with no `xfail`.
4. Migration run up/down on a copy of production data; every `tour_images` row has a `media_id`.
5. Public store test: no unprocessed key ever written there.
6. Docs and generated files updated in the same PR.
7. Merged, Railway deployed, `/ready` OK, Jobs run shows `media_deleted`/`media_reset` counts.
8. Ahmed has run the test list below and said go.

**What Ahmed tests after M1:** the current website still adds, reorders and deletes tour photos exactly as before. In `/docs`: create an upload for `tour_photo`, send a file to the returned URL (a small HTML test page or `curl` from the PR description), complete, poll until `ready`, open the three URLs (sizes differ, no GPS in EXIF), then attach it to a draft tour. A file over 10 MB is refused by the bucket. An upload that is never completed disappears after the next Jobs run past one hour. In Neon's console, `media-private` holds no leftover `raw/` files.

---

## Phase M2: website, admin, backfill (PR `feat/media-m2`)

### Task M2.1: website uploader

- [ ] `features/media/api.ts`: `createUpload`, `complete`, `getMedia` on the generated client.
- [ ] `features/media/upload.ts`: `uploadMedia(file, purpose, {onProgress, signal})`: `fitForUpload` (moved here from provider/tours), create with a random `Idempotency-Key`, POST form to `upload.url` with `fields` via `XMLHttpRequest` (progress), or PUT to the proxy URL; complete; poll 0.5 → 1 → 2 s… up to 30 s; one retry on network error with the same key. Errors mapped to the catalog messages.
- [ ] `<MediaImage>`: `srcset` from `urls` with widths 320/960/2048, `sizes` prop, `loading="lazy"`, width/height.
- [ ] Tests (vitest): progress, retry, failed processing message, srcset output.
- [ ] Commit: `feat(web): media uploader and responsive images`.

### Task M2.2: tour photos and pages use it

- [ ] `TourPhotos.tsx`: `uploadMedia` then `POST images {media_id, alt_text}`; progress bar per photo; up to 3 in parallel; failures list kept.
- [ ] `TourPhoto` and cards/search/detail/admin pages use `<MediaImage>` with the right `sizes` (cards `thumb`/`medium`, gallery `large`).
- [ ] Commit: `feat(web): tour photos upload directly`.

### Task M2.3: admin Media page and routes

- [ ] `GET /admin/media` (filters, keyset, totals per purpose and % of `MEDIA_STORAGE_BUDGET_BYTES` = 5 GB), `DELETE /admin/media/{id}` with `reason_code`, audited `media.removed`, detach hook so tours drop the photo (registered by tours through `api.on_removed("tour", handler)`).
- [ ] `features/admin/media/`: usage bar, table, failed reasons, remove dialog. Link in the admin menu.
- [ ] Commit: `feat(media): admin usage page`.

### Task M2.4: backfill and reconcile jobs

- [ ] `lifecycle.backfill(limit=20)`: legacy items (only `large`, no width) → read the public `large`, make `thumb` + `medium`, fill width/height/size. `Job("media_backfill")`, returns 0 when finished.
- [ ] `lifecycle.reconcile(limit=1000)`: on Mondays (UTC), list `m/`, `tours/`, `raw/`, `d/` and log unknown keys and raw keys older than 1 day as `media_orphan_found` (no delete). `Job("media_reconcile")`.
- [ ] Commit: `feat(media): backfill and reconcile`.

### Task M2.5: remove the old path, finish the kit

- [ ] Remove multipart branch of `POST /provider/tours/{id}/images` and its middleware rule; migration `0014` drops `tour_images.storage_key`.
- [ ] `docs/media/README.md` (M§12 checklist, purposes, CORS, settings), `docs/media/schema.sql` from `pg_dump --schema-only -t media`.
- [ ] Regenerate docs; PR `feat/media-m2`, CI green, Ahmed's go, merge, check live. **Stop for Ahmed to test.**

**Definition of done, M2**

1. Every M2 box checked; CI green.
2. All legacy items have three variants (backfill count reached 0 on production).
3. The first `media_reconcile` run on production logs no orphans (or each one explained).
4. Docs and generated files updated; `grep -r storage_key backend/app` empty.
5. Merged, deployed, `/ready` OK. Ahmed has tested and said go.

**What Ahmed tests after M2:** add 5 phone photos to a tour and watch each progress bar; the home page and search load small images (browser dev tools → Network shows `thumb`/`medium` files, ~20–120 KB); the admin Media page shows usage and lets him remove a photo with a reason (it disappears from the tour and shows in the Audit log); old tours' photos also have small versions.
