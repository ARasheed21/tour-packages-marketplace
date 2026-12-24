# The media service

Uploads of any kind: tour photos, provider logos and bank confirmations now; avatars, review
photos and private documents when their features come. A feature never touches a bucket: it takes a `media_id` from
the client and attaches it. The module is built to be copied into another project. The design
and its reasons are in the [spec](../superpowers/specs/2026-12-20-media-service-design.md).

Phases: M1 (the service and the API) and M2 (the website uploader, the admin Media page, the
backfill of smaller sizes for old photos, the weekly orphan report, and this kit).

## How an upload works

```text
1. POST /api/v1/media/uploads        {purpose, filename, content_type, size_bytes}
   Idempotency-Key: <random>         (optional; the same key within an hour = the same item)
   -> 201 {media_id, upload: {mode, method, url, fields, expires_at}}

2. Send the file as `upload` says, within 10 minutes:
   direct (hosted): POST a multipart form to `url` (the private bucket): every entry of
                    `fields` first, then the file as `file`. The bucket checks type and size.
   proxy (local):   PUT the raw file to `url` (this API) with the access token. This also
                    completes the upload, so step 3 is not needed.

3. POST /api/v1/media/{id}/complete  -> 202, status `uploaded`
4. GET  /api/v1/media/{id}           poll (0.5 s, 1 s, 2 s ... up to 30 s) until `ready` or
                                     `failed` (then `error_code` says why)
5. Use it: POST /api/v1/provider/tours/{tour_id}/images {media_id, alt_text}
```

The website does all of this in `uploadMedia(file, purpose, {onProgress, signal})`
(`frontend/src/features/media/upload.ts`): it shrinks big photos first, sends with
`XMLHttpRequest` for a progress bar, retries once on a failed connection or an expired link with
the same key, and maps `error_code` to words. `<MediaImage urls sizes>` shows the result with a
`srcset` (320w, 960w, 2048w), so a phone loads the small version. Since the upload goes straight
to the bucket, the website's `Content-Security-Policy` must allow the bucket's address in
`connect-src`, and in `img-src` to show the photos (`frontend/public/_headers`).

To try it without the website, `scripts/upload_media.py` does all of this for one file, in
either mode, with an access token from `POST /auth/login`:

```bash
cd backend
uv run python scripts/upload_media.py photo.jpg \
  --api https://tour-packages-marketplace-production.up.railway.app/api/v1 \
  --token <access token> --tour <id of one of your draft tours>
```

## Statuses

| Status       | Meaning                                                                                                                                                             |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pending`    | The item exists; the file has not arrived. Removed after 1 hour.                                                                                                    |
| `uploaded`   | The file is in quarantine (`raw/{id}` in the private bucket), waiting for the worker.                                                                               |
| `processing` | The worker has it. Back to `uploaded` if the worker dies (after 10 minutes), and `failed` after 3 attempts.                                                         |
| `ready`      | Versions stored; `urls` filled. Unattached ready items are removed after 24 hours.                                                                                  |
| `failed`     | `error_code`: `unsupported_content`, `too_many_pixels`, `too_large`, `missing_upload`, `storage_error`, `processing_stopped`. Removed after 24 hours. Never served. |
| `deleted`    | Let go by its feature or owner. The cleanup job removes files, then the row.                                                                                        |

## Purposes

Each kind of upload is configuration in `app/media_config.py`; a new kind needs no code.

| Purpose              | Types           | Max   | Versions                          | Visibility                | Quota per owner | Who may upload     |
| -------------------- | --------------- | ----- | --------------------------------- | ------------------------- | --------------- | ------------------ |
| `tour_photo`         | JPEG, PNG, WebP | 10 MB | thumb 320, medium 960, large 2048 | public                    | 500 MB          | approved providers |
| `provider_logo`      | JPEG, PNG, WebP | 5 MB  | thumb, medium (square)            | public                    | 10 MB           | providers          |
| `avatar`             | JPEG, PNG, WebP | 5 MB  | thumb, medium (square)            | public                    | 10 MB           | nobody yet         |
| `review_photo`       | JPEG, PNG, WebP | 10 MB | thumb, medium, large              | public                    | 50 MB           | nobody yet         |
| `document`           | PDF             | 5 MB  | none                              | private (10-minute links) | 25 MB           | nobody yet         |
| `payout_proof`       | PDF             | 5 MB  | none                              | private (10-minute links) | none            | admins             |
| `payout_proof_image` | JPEG, PNG, WebP | 10 MB | large                             | private (10-minute links) | none            | admins             |

Who may upload what is the host's decision, in `app/integrations/media.py`. A purpose that no
feature uses yet is closed there.

The quota counts what an owner's files take, or may still take: the announced size while the
upload form can be used (a bit over an hour), and removed files until the cleanup has deleted
them. The form takes no more than the announced size. When all uploads together reach 90% of the
free storage, uploads with a quota are refused (`MEDIA_STORAGE_FULL`); the rest is kept for the
bank confirmations of admins.

The provider who was paid can open the two proofs of a payout too.

## Using it from a feature

```python
from app.modules.media import api as media_api

await media_api.attach(
    session, media, media_id, owner_id=user.id, purpose="tour_photo", target=("tour", tour.id)
)
session.add(TourImage(tour_id=tour.id, media_id=media_id, ...))
await session.commit()  # both or neither
```

- `attach` needs the item `ready`, of the same owner and purpose. It holds the item's row lock
  until the commit, so the cleanup job cannot remove it meanwhile. Attaching to the same target
  twice is fine; to another target is `MEDIA_ALREADY_ATTACHED`.
- `detach(session, media, ids)` when the feature lets go: remove your own row in the same
  transaction; the cleanup job removes the files.
- `views(session, media, ids)` gives many items' URLs in one query, for lists.
- `ingest(session, media, owner_id, purpose, data, filename)` stores an image the server itself
  has (seed data, an import) in one step. Users' uploads never take this way.
- Only `app.modules.media.api` may be imported from outside the module (boundary test).

## Admins

`GET /admin/media/usage` gives the count and bytes per purpose against the free storage
(`STORAGE_BUDGET_BYTES` in `app/media_config.py`, 5 GB), `GET /admin/media` every item (filters:
`status`, `purpose`, `owner_id`, `attached`), and `DELETE /admin/media/{id}` with
`{"reason_code": ...}` removes any item. If a feature uses it, the feature's removal hook (in
`MediaContext.removed_hooks`, by `attached_type`) drops it first, under the feature's own lock;
tours remove the photo. The removal is in the audit log as `media.removed`. The website shows
this as **Admin → Media**.

## Storage

| Where                                | What                                 | Key                               |
| ------------------------------------ | ------------------------------------ | --------------------------------- |
| Private bucket (`S3_PRIVATE_BUCKET`) | raw uploads in quarantine            | `raw/{media_id}`                  |
| Private bucket                       | private files (documents)            | `d/{media_id}/{sha8}.pdf`         |
| Public bucket (`S3_BUCKET`)          | processed image versions             | `m/{media_id}/{name}-{sha8}.webp` |
| Public bucket                        | photos from before the media service | `tours/...`                       |

Keys are never reused, so every file is stored with `Cache-Control: public, max-age=31536000,
immutable`. Without `S3_BUCKET` (development, tests), both stores are local folders
(`MEDIA_ROOT`, `MEDIA_LOCAL_PRIVATE_ROOT`) and uploads go through the API (proxy mode); private
links are signed `/media-private/...` addresses that the API checks.

`scripts/check_object_storage.py` checks a real S3-compatible service for everything this needs:
the form's size range enforced, HEAD, `Cache-Control` kept, presigned GET on the private bucket,
and CORS from the website.

## Lifecycle

The `media_cleanup` job runs in the half-hourly tick, 200 items at a time:

1. Items stuck in `processing` for 10 minutes go back to `uploaded`.
2. Due items (expired `pending`, unattached `ready` past 24 hours, `failed` older than 24 hours,
   `deleted`) are marked `deleted` under their row locks, skipping rows another transaction
   holds (an attach in progress).
3. Their files are deleted with no transaction open. Rows whose files are all gone are deleted;
   the rest stay `deleted` and are tried again next tick.
4. Raw files of `ready` items that could not be deleted after processing are deleted.

Two more jobs in the same tick:

- `media_backfill` (20 a tick, within the tick's time): photos from before the media service have
  only their `large` file and no measurements. It reads that file, makes `thumb` and `medium`,
  and records width, height and size. It answers `media_backfilled` and `media_backfill_left`;
  once the latter is 0 it never has work again. A broken or missing old file gets `error_code`
  `backfill_failed` and stays as it was. The admin page counts what is left ("without sizes").
- `media_reconcile` (the first tick of each Monday, UTC, 1000 keys): lists `m/` and `tours/` in
  the public bucket and `raw/` and `d/` in the private one, and logs `media_orphan_found` for each
  key no item knows and each raw upload older than a day. It deletes nothing. It answers
  `media_keys_checked` and `media_orphans`; any orphan is worth a look in the logs.

The worker step `MediaProcess` claims at most 2 items per pass and decodes one image at a time
per process. It runs right after `complete` (the app is awake then) and in every tick.

## Adopting it in another project

Copy `app/contracts/media.py`, `app/modules/media/`, the additions to `app/core/storage.py`
and `app/core/images.py`, and `frontend/src/features/media/`. Create the table from
[`schema.sql`](schema.sql) (or the migration `0013_media.py`). Then provide:

1. A purposes file like `app/media_config.py`.
2. A `MediaAccess` (`app/modules/media/ports.py`): `may_upload` and `may_read`, about 15 lines.
3. Two buckets (public and private) with the same keys, and a CORS rule on the private one
   (`backend/scripts/set_media_cors.py` sets and checks it).
4. The settings `S3_*`, `S3_PRIVATE_BUCKET`, `MEDIA_UPLOAD_MODE`.
5. In the app: a `MediaContext` on `app.state.media` (with `audit` and `removed_hooks` for the
   admin routes), `MediaProcess` in the worker, `cleanup_media`, `backfill_media` and
   `reconcile_media` in the scheduler, both routers, and a body limit for `/media/{id}/content`.
6. On the website: the bucket's address in `connect-src` and `img-src`.

Then, in a feature, take a `media_id` from the client and call `attach()` in the same
transaction as the feature's own row.
