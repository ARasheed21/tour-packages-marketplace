# Media / File Service — Design

Date: 2026-12-20 · Status: **approved 2026-12-20** with the default answers in §15 · Repo: `ARasheed21/tour-packages-marketplace` (main at `bc6e2e0`)

Third reusable helper service, after notifications (PRs 22–25) and audit (PRs 26–27).

---

## 1. Intent and why

Every project Ahmed plans (tours, hotels, restaurants, events, e-learning) needs uploads: photos, logos, avatars, documents. Today the marketplace handles one kind (tour photos) inside the tours module. This design pulls that into a **media service** that any feature, and any future project, uses the same way: ask for an upload, confirm it, then keep only a `media_id`.

It does two jobs:

1. **For the marketplace:** faster pages (right-sized pictures with `srcset` instead of one 2048 px image everywhere), uploads that don't tie up the API, no stray files left in the bucket, and a ready path for provider logos, avatars, review photos and verification documents.
2. **For Ahmed's portfolio and learning:** object storage, presigned URLs, direct-to-bucket uploads, async processing with a worker, image variants, cache headers, idempotent APIs, quotas, a lifecycle with orphan cleanup, and a storage adapter that hides the provider.

### What exists today (`main` at `bc6e2e0`)

| Part | Where | What it does |
| --- | --- | --- |
| Storage adapter | `app/core/storage.py` | `Storage` protocol (`save`, `delete`, `url`). `LocalStorage` (disk, served at `/media`) and `S3Storage` (boto3, path-style, `immutable` cache header, random keys). Chosen by `S3_BUCKET`. |
| Image safety | `app/core/images.py` | Pillow: only JPEG/PNG/WebP by content, pixel limits (40 MP JPEG, 16 MP PNG/WebP), bomb guard, EXIF orientation fixed, shrink to 2048 px, re-encode WebP q82 with all metadata dropped. One decode at a time (`ThreadPoolExecutor(1)`). |
| Tour photos | `modules/tours/images.py`, `router.py`, `models.py` | `POST /provider/tours/{id}/images` (multipart, 5 MB, 20/min per user), reorder, delete. Table `tour_images(storage_key, alt_text, sort_order)`. Max per tour from admin settings (default 10). |
| Body limit | `core/middleware.py` | 1 MB for JSON, 5 MB + 64 KB only for the tour image path. |
| Website | `features/provider/tours/TourPhotos.tsx`, `photo-size.ts` | Shrinks phone photos in the browser before sending, uploads one by one, reorder, cover = first. |
| Production | `docs/runbooks/deploy.md` | **Neon object storage**, bucket `tour-images`, `public_read`, Frankfurt. Not Supabase. |

What's good: content checks, metadata stripping, random immutable keys, a provider-neutral adapter, cleanup of files when rows are deleted.

What's missing:

- **One size for everything.** A 2048 px WebP (often 300–600 KB) is sent for the 300 px cards on the home page and search results.
- **Uploads go through the API.** Every byte crosses Railway inside the request, which is held open while Pillow decodes. Only one image decodes at a time, so a provider adding 10 photos waits on each.
- **Tied to tours.** Avatars, provider logos, review photos or a hotel project would copy the same code again.
- **Leaks are possible.** If the process dies between `storage.save()` and the commit, a file stays in the bucket with no row. Neon accepts lifecycle rules but **does not run them** (see §3), so nothing ever removes such a file.
- **No private files.** The only bucket is `public_read`. Provider licence documents could not be stored safely.
- **No quotas or usage view.** Nobody can see how much of the 5 GB free storage is used.

## 2. Goals, non-goals, anti-goals

**Goals**

- G1. **One contract** (`app/contracts/media.py`, stdlib + pydantic) describing a media item, its purpose rules and its variants. Another project copies it unchanged.
- G2. **Purposes as configuration:** each kind of upload (`tour_photo`, `provider_logo`, `avatar`, `review_photo`, `document`) declares allowed types, max bytes, variants, visibility and per-owner quota in one file. A new kind is config, not code.
- G3. **Direct uploads:** the browser sends the file straight to the bucket with a short-lived presigned POST. The API never holds the bytes during a request. A proxy mode (upload through the API) stays for local development, tests and as a fallback.
- G4. **Quarantine, then process:** raw uploads land in a **private** bucket. A worker step checks the real content, strips metadata and writes WebP variants (`thumb` 320, `medium` 960, `large` 2048) to the public bucket. Nothing a user sent is ever served as is.
- G5. **Lifecycle we control:** statuses `pending → uploaded → processing → ready | failed`, plus `attached`/`detached`. A tick job deletes expired uploads, unattached items and failed items, and their files, in batches.
- G6. **Idempotent and safe to retry:** creating an upload takes an `Idempotency-Key`. Complete, attach and delete can be called twice with the same result.
- G7. **A boundary:** `app/modules/media` imports only `app.core` and `app.contracts`. Other modules use it only through `app/modules/media/api.py`. Enforced by the boundary test.
- G8. **Existing photos migrate in place:** no file is moved or re-uploaded. Each `tour_images` row gets a `media` row pointing at its current key; the worker adds the missing smaller variants afterwards.
- G9. **Private files:** private items are served only through presigned GET links that expire in 10 minutes, after an access check.
- G10. **Usage and quotas:** bytes per owner and in total, shown on an admin page, with a per-owner limit per purpose.

**Non-goals (this project)**

- Video or audio transcoding. Too heavy for Railway Free; a `video` purpose can be added later with an outside service.
- On-the-fly image resizing (imgproxy, thumbor). It needs its own server; three fixed variants cover our pages.
- A CDN now. Neon serves from Frankfurt with no edge cache. `MEDIA_PUBLIC_URL` can point at a CDN later without code changes.
- Virus scanning of documents (ClamAV needs ~1 GB RAM). Documents are limited to PDF, checked by signature, served as downloads only.
- Resumable or multipart uploads (our files are at most 10 MB).

**Anti-goals (a failure even if it works)**

- Serving any file exactly as a user sent it (EXIF GPS leaks, polyglot files, SVG scripts).
- A raw upload ever being readable from the public bucket.
- A file in a bucket that no row knows about, for longer than one day.
- A feature module that reads bucket keys or builds URLs itself.

## 3. Constraints

| Constraint | Consequence |
| --- | --- |
| No card-requiring hosts (Ahmed's rule). Railway Free sleeps when idle, small memory. | Keep Neon object storage (free, already live). One decode at a time stays. No new service. |
| **Neon object storage** (checked 2026-12-20): Free plan 5 GB per project; S3-compatible; presigned GET/PUT and browser form POST uploads supported; CORS rules supported; access level `private` or `public_read`, fixed at creation; **lifecycle rules are stored but not run**; no edge caching; presigned URLs last at most 7 days. | A second, private bucket for raw uploads and private files. Our own cleanup job. Long cache headers on immutable keys. |
| The tick (`POST /internal/tick`) every 2 hours, 25 s budget. The in-process worker wakes on commits while the app is awake. | Processing is a worker **step** (runs right after `complete`, the user is online so the app is awake). Cleanup is a tick job, max 200 items per tick. |
| Code work runs on Ahmed's PC through Remote Control; C: nearly full. | **No new dependencies.** Pillow, boto3 and moto are already in. No `python-magic` (it needs the libmagic system library); type checks use Pillow plus a small signature table. |
| Project rules: UTC, one PR per phase, CI green, Claude merges after Ahmed's go, stop after each phase. | Two phases, two PRs (§13). |

### Why not Supabase Storage (suggested earlier in the chat)

Neon already holds the bucket and the database, needs no new account or keys, gives 5 GB free (Supabase gives 1 GB), and supports everything this design uses. Supabase Free also pauses inactive projects. The adapter keeps the door open: Supabase, Backblaze B2 or R2 are an `S3_ENDPOINT_URL` change away.

## 4. Options compared

| | Option | Verdict |
| --- | --- | --- |
| **A** | **Own media module on the existing adapter:** presigned direct uploads into a private bucket, worker processing into the public bucket, our own lifecycle. | **Recommended.** No new dependency or host. Builds on code that works in production. Teaches the most. |
| B | `sqlalchemy-file` (from the open-source research) | Rejected. It stores the file inside the request (no direct uploads), is built around sync storage drivers (Apache libcloud), and has no variants or lifecycle. |
| C | Keep uploads through the API, only add variants. | Simpler, but keeps the held-open requests and gives no quarantine or private files. Kept as the **proxy mode** inside A. |
| D | Hosted image service (Cloudinary, ImageKit, Uploadcare free tiers). | Rejected: another vendor and account, limits on transformations, and less to learn. Possible later through the adapter. |

## 5. Architecture

```text
 browser                    API (Railway)                         Neon object storage
 ───────                    ─────────────                         ───────────────────
 1 POST /media/uploads ───▶ create media row (pending)
                            presign POST to media-private ──────▶
   ◀── {media_id, url, fields}
 2 POST file ─────────────────────────────────────────────────▶ media-private/raw/{id}
 3 POST /media/{id}/complete ▶ HEAD object (size, exists) → status uploaded, wake worker
                            ┌ worker step MediaProcess ┐
                            │ GET raw → check → variants│ ──────▶ tour-images/m/{id}/{variant}-{hash}.webp
                            │ delete raw → ready        │ ──────▶ (delete raw)
                            └───────────────────────────┘
 4 GET /media/{id} (poll) ◀─ status ready + urls
 5 POST /provider/tours/{t}/images {media_id, alt_text} → tours calls media.attach()
 tick every 2h: media_cleanup (expired/unattached/failed/detached), media_backfill (legacy variants)
```

```text
 app/contracts/media.py      MediaStatus, Visibility, VariantSpec, PurposeSpec, MediaView   (stdlib + pydantic)
 app/media_config.py         the marketplace's purposes (tour_photo, provider_logo, avatar, review_photo, document)
 app/core/storage.py         Storage protocol grows: presign_post, presign_get, head, get; two buckets
 app/core/images.py          unchanged checks, plus make_variants()
 app/modules/media/
     models.py      Media (table media)
     service.py     create_upload, receive (proxy), complete, attach, detach, delete, view
     processing.py  MediaProcess worker step
     lifecycle.py   cleanup(), backfill()
     router.py      /media/*, /admin/media/*
     api.py         the only import other modules may use
     ports.py       MediaAccess (may this user read a private item?)
 app/integrations/media.py   MarketplaceMediaAccess (owner, admin, booking-based rules)
```

## 6. The contract (`app/contracts/media.py`)

```python
class MediaStatus(StrEnum):
    PENDING = "pending"        # row exists, file not received yet
    UPLOADED = "uploaded"      # file is in quarantine, waiting for the worker
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"          # error_code says why; never served

class Visibility(StrEnum):
    PUBLIC = "public"          # variants in the public bucket, permanent URLs
    PRIVATE = "private"        # stays in the private bucket, presigned GET only

class VariantSpec(BaseModel):  # images only
    name: str                  # "thumb" | "medium" | "large"
    max_side: int              # 320 | 960 | 2048
    quality: int = 82
    crop: Literal["fit", "square"] = "fit"   # avatars use square

class PurposeSpec(BaseModel):
    name: str                          # "tour_photo"
    kind: Literal["image", "document"]
    content_types: frozenset[str]      # {"image/jpeg", "image/png", "image/webp"}
    max_bytes: int                     # 10 MB for photos, 5 MB documents
    visibility: Visibility
    variants: tuple[VariantSpec, ...]  # empty for documents
    owner_quota_bytes: int | None      # per owner, across this purpose
    unattached_ttl: timedelta = timedelta(hours=24)

class MediaView(BaseModel):            # what other modules and the API return
    id: UUID; purpose: str; status: MediaStatus
    content_type: str | None; size_bytes: int | None
    width: int | None; height: int | None
    urls: dict[str, str]               # {"thumb": ..., "medium": ..., "large": ...} or {"file": ...}
    error_code: str | None
```

The marketplace's purposes (`app/media_config.py`, defaults Ahmed can change in §15):

| Purpose | Types | Max | Variants | Visibility | Quota per owner |
| --- | --- | --- | --- | --- | --- |
| `tour_photo` | JPEG, PNG, WebP | 10 MB | thumb, medium, large | public | 500 MB |
| `provider_logo` | JPEG, PNG, WebP | 5 MB | thumb, medium (square) | public | 10 MB |
| `avatar` | JPEG, PNG, WebP | 5 MB | thumb, medium (square) | public | 10 MB |
| `review_photo` | JPEG, PNG, WebP | 10 MB | thumb, medium, large | public | 50 MB |
| `document` | PDF | 5 MB | none | private | 25 MB |

M1 wires only `tour_photo` into a feature. The others are defined and tested so a later feature only calls `attach()`.

## 7. Data model (migration `0013_media`)

```text
media
  id                uuid7 PK
  owner_id          uuid NOT NULL          -- no FK: the module doesn't know users (boundary)
  purpose           text NOT NULL
  visibility        text NOT NULL
  status            text NOT NULL          -- MediaStatus
  idempotency_key   text NULL              -- unique (owner_id, idempotency_key)
  filename          text NULL              -- sanitised, for Content-Disposition of documents
  declared_type     text NOT NULL          -- what the client said
  content_type      text NULL              -- what we found
  size_bytes        bigint NULL            -- of the stored result (sum of variants)
  width, height     int NULL
  checksum_sha256   text NULL              -- of the raw upload, to spot duplicates
  raw_key           text NULL              -- private bucket, cleared after processing
  variants          jsonb NOT NULL '{}'    -- {"thumb": {"key","w","h","bytes"}, ...}
  attached_type     text NULL, attached_id uuid NULL, attached_at timestamptz NULL
  attempts          int NOT NULL 0, next_attempt_at timestamptz NULL
  error_code        text NULL
  expires_at        timestamptz NULL       -- pending: +1h; ready & unattached: +ttl
  created_at, updated_at timestamptz
Indexes: (status, next_attempt_at) partial on uploaded; (expires_at) partial where not null;
         (owner_id, purpose); (attached_type, attached_id); unique (owner_id, idempotency_key)
```

`tour_images` gains `media_id uuid NOT NULL REFERENCES media(id)` (unique). `storage_key` stays for one release (M1) and is dropped in M2.

**Backfill in the migration:** for each `tour_images` row, insert a `media` row with `status=ready`, `purpose=tour_photo`, `owner_id` = the tour's provider user, `variants={"large": {"key": storage_key}}`, `attached_type='tour'`, `attached_id=tour_id`, `content_type='image/webp'`. Width, height and size are filled by the backfill job (§9.3). No file moves. Downgrade drops the column and the table; `storage_key` was kept, so nothing is lost.

**Storage keys:** raw `raw/{media_id}` (private bucket). Variants `m/{media_id}/{variant}-{sha8}.webp` (public bucket). Documents `d/{media_id}/{sha8}.pdf` (private bucket). Keys are never reused, so files are `Cache-Control: public, max-age=31536000, immutable`. Legacy keys (`tours/...`) stay valid.

## 8. API

All under `/api/v1`, JSON, the usual error envelope and keyset pages.

| Method & path | Who | What |
| --- | --- | --- |
| `POST /media/uploads` | signed-in, allowed for the purpose | Body `{purpose, filename, content_type, size_bytes}`. Header `Idempotency-Key` (optional, same key → same answer for 1 h). Checks type, size and quota up front. Returns `201 {media_id, upload: {mode: "direct"|"proxy", method, url, fields, expires_at}}`. Rate limit 30/min per user. |
| `PUT /media/{id}/content` | owner | **Proxy mode only** (local dev, tests, or `MEDIA_UPLOAD_MODE=proxy`). Raw body, limit = the purpose's `max_bytes`. Saves to the private store, then acts like `complete`. |
| `POST /media/{id}/complete` | owner | HEADs the raw object: exists, size within limit and equal to the declared size ± 0. Moves to `uploaded`, wakes the worker. `202 MediaView`. Calling it again returns the current state. |
| `GET /media/{id}` | owner, admin, or `MediaAccess` says yes | `MediaView`. The website polls this (0.5 s, 1 s, 2 s, … up to 30 s) until `ready` or `failed`. Private items get fresh 10-minute links. |
| `DELETE /media/{id}` | owner, only if not attached | `204`. Marks for deletion; the job removes files. |
| `GET /admin/media` | admin | Filters: status, purpose, owner, attached or not. Totals: count and bytes per purpose, % of the 5 GB. |
| `DELETE /admin/media/{id}` | admin | Removes any item; if attached, the owning module is told through the detach hook (tour photo disappears). Audited as `media.removed` with a reason code. |

**Tour photos change:**

- `POST /provider/tours/{id}/images` now takes JSON `{media_id, alt_text}`. The tours service checks the tour is editable and has room, then calls `media.attach(session, media_id, owner=user.id, purpose="tour_photo", target=("tour", tour_id))` in the same transaction. Attach requires `ready` and the same owner.
- The old multipart form on the same path keeps working **for M1 only** (content type decides), implemented as create + proxy upload + process inline + attach, so the current website works untouched until M2.
- `TourImageOut` adds `media_id` and `urls {thumb, medium, large}`. `url` stays (= large) for old clients.
- Delete and reorder are unchanged; delete calls `media.detach()`.

**Error codes added:** `MEDIA_TYPE_NOT_ALLOWED` (415), `MEDIA_TOO_LARGE` (413), `MEDIA_QUOTA_EXCEEDED` (409), `MEDIA_NOT_UPLOADED` (409, complete before the file arrived), `MEDIA_SIZE_MISMATCH` (422), `MEDIA_NOT_READY` (409, attach too early), `MEDIA_ALREADY_ATTACHED` (409), `MEDIA_WRONG_PURPOSE` (422), `MEDIA_PROCESSING_FAILED` (as `error_code` on the item: `UNSUPPORTED_CONTENT`, `TOO_MANY_PIXELS`, `CORRUPT`).

## 9. Processing and lifecycle

### 9.1 Direct upload details

- Presigned **POST** (not PUT), because its policy can carry `content-length-range [1, max_bytes]` and a fixed `Content-Type`, so the bucket itself refuses oversized files. Expires in 10 minutes.
- **Must be verified on Neon in the first task (M1.1)**: that POST policies are enforced (size range), that CORS allows our site origin, and that a second bucket works with the same keys. Fallback if the size range isn't enforced: presigned PUT with a signed `Content-Length`; and `complete` re-checks the size with HEAD in every case, deleting oversized raw files.
- CORS on `media-private`: allow `POST` from `SITE_URL` (and `localhost:5173` in dev) only. The public bucket needs only `GET`.

### 9.2 The `MediaProcess` worker step

Joins the existing worker next to `OutboxRelay` and `DeliveryStep` (same `Step` protocol, same wakeup event):

1. Claim up to 2 `uploaded` rows whose `next_attempt_at` is due, `FOR UPDATE SKIP LOCKED`, set `processing`, commit.
2. Download the raw object (max `max_bytes`). Images: `core/images.py` checks (Pillow format by content, pixel limits, bomb guard, orientation), then `make_variants()` writes each size as WebP with all metadata dropped, never upscaling. Documents: first bytes must be `%PDF-`, size checked, stored as `application/pdf` with `Content-Disposition: attachment`.
3. Upload results, then in one transaction: set `variants`, `width`, `height`, `size_bytes`, `content_type`, `status=ready`, `expires_at = now + unattached_ttl` (if not attached), clear `raw_key`. Then delete the raw object.
4. Content errors → `failed` with `error_code`, raw deleted at once. Storage or network errors → back to `uploaded` with `backoff_delay()`; after 3 attempts → `failed` (`STORAGE_ERROR`).
5. A `processing` row older than 10 minutes (process died) is picked up again by the cleanup job.

Decoding stays one at a time per process (`_worker` executor), so memory stays as today.

### 9.3 Tick jobs

- `media_cleanup` (max 200 items per tick): delete files and rows for `pending` past `expires_at` (1 h), `ready` + unattached past `expires_at` (24 h), `failed` older than 24 h, items marked deleted; reset stuck `processing`. Files first, then the row; a failed file delete is retried next tick.
- `media_backfill` (M2, max 20 items per tick): legacy items with only a `large` variant get `thumb` and `medium` made from it, plus width, height, size. Stops itself once none are left.
- `media_reconcile` (M2, weekly via a day check, max 1000 keys): lists the bucket prefixes and logs (does not delete) keys that no row knows. Gives Ahmed confidence the anti-goal holds.

## 10. Security

- Owner checks on every item route; private reads go through the `MediaAccess` port (marketplace rules: owner, admins, later "provider of a booking can see the traveler's document").
- Allowlists per purpose; content checked by real bytes, never the extension or declared type. No SVG, no HEIC (browsers can't show it) — the website's `fitForUpload` already converts big phone photos.
- Size enforced three times: website, bucket policy, HEAD on complete; and pixels in Pillow.
- Raw uploads live only in the private bucket and are deleted after processing. Public URLs only ever point at re-encoded variants.
- Random ids in keys, nothing guessable, filenames never in keys.
- Documents served as downloads with `nosniff`. Presigned GET links 10 minutes.
- Rate limits: create upload 30/min per user; proxy upload keeps the body limit per purpose (middleware learns the `/media/{id}/content` path).
- Audit: `media.removed` (admin). Owners' own uploads aren't audited (too noisy); attaching a tour photo is already part of the tour's history.
- Threat-model section added: polyglot files, bomb images, quota exhaustion, presign replay (10 min, one key per media id, overwriting your own raw file only).

## 11. Website (M2)

- `features/media/`: `uploadMedia(file, purpose, onProgress)` (create → POST to the bucket with `XMLHttpRequest` for progress → complete → poll), with one retry on network errors and the same `Idempotency-Key` for retries.
- `<MediaImage media sizes>` renders `srcset` from `thumb/medium/large` with `loading="lazy"`, width and height to stop layout jumps.
- `TourPhotos.tsx` uses `uploadMedia` with a progress bar per photo and sends up to 3 in parallel (processing is queued server-side). Cards and search results use `thumb`/`medium`.
- Admin **Media** page: usage bar against 5 GB, totals per purpose, failed items with reason, remove with reason.

## 12. Reuse kit (how another project adopts it)

Copy `app/contracts/media.py`, `app/modules/media/`, the `core/storage.py` and `core/images.py` additions, and `frontend/src/features/media/`. Provide: a purposes file, a `MediaAccess` implementation (~15 lines), two buckets plus CORS, the `S3_*` settings, and register `MediaProcess` (worker) and `media_cleanup` (scheduler). Then in a feature: take a `media_id` from the client and call `attach()` in the same transaction. `docs/media/README.md` holds the checklist, and `docs/media/schema.sql` the table for a fresh project.

## 13. Delivery order (becomes the plan)

| Phase | PR | Content |
| --- | --- | --- |
| **M1** | `feat/media-m1` | Neon check (POST policy, CORS, second bucket), contract + purposes + boundary, storage adapter additions, migration 0013 with backfill, media API (direct + proxy), `MediaProcess` with variants, `media_cleanup` job, tour photos switched to `media_id` (old multipart kept), `TourImageOut.urls`, docs. Website unchanged and still working. **Ahmed creates the private bucket and sets 2 variables before merge.** Stop for Ahmed to test. |
| **M2** | `feat/media-m2` | Website uploader with direct upload and progress, `srcset` everywhere, admin Media page, `media_backfill` and `media_reconcile`, remove the old multipart path and `storage_key`, reuse kit. Stop for Ahmed to test. |

## 14. Testing

- **Unit:** purpose validation, key naming, variant sizes (never upscale, square crop), PDF signature, idempotency key handling, backoff.
- **Integration (moto S3, already a dev dependency):** full direct flow with a real presigned POST against moto; proxy flow; complete before upload; size mismatch; quota; wrong owner; attach not-ready / wrong purpose / twice; worker happy path, bad image → failed, storage error → retry → failed; cleanup of each expiry case; stuck processing reset; migration up/down with existing tour images; tours endpoints old and new.
- **Contract:** boundary test covers `app/modules/media` and only `media/api.py` imported from outside; OpenAPI, error catalog, authorization matrix current.
- **Security:** `tests/security/` gets polyglot (JPEG + HTML), decompression bomb, EXIF GPS removed, SVG refused.
- **Manual on Neon (M1.1 and after deploy):** a real direct upload from the browser, a size-violating POST refused, raw object gone after processing.

## 15. Questions for Ahmed (each has a default)

- **Q1. Storage:** stay on Neon object storage and add a private bucket. *Default: yes* (free 5 GB, already live). Alternative: Supabase Storage.
- **Q2. Direct uploads** to the bucket with the proxy mode as a fallback. *Default: yes.*
- **Q3. Keep raw originals?** *Default: no*, delete after processing (privacy and space). Keeping them would allow re-processing later but doubles storage.
- **Q4. Limits:** photos up to 10 MB (today 5), quotas as in §6 (provider 500 MB of tour photos). *Default: yes.*
- **Q5. Scope:** M1–M2 switch only tour photos; logos, avatars, review photos and documents are defined and tested but get their screens with the features that need them. *Default: yes.*

## 16. Left to the builder

Helper names, exact poll timings, the admin page layout, and whether `media_reconcile` runs weekly by day-of-week check or by a stored "last run" value.
