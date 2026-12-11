# Backend Plan 3: Tours and Public Browsing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Approved providers create tours with images and dates and submit them for review, admins moderate them, and anyone can search and browse the published ones.

**Architecture:** One new module, `tours`, layered like the others. All status changes go through one transition table, with the tour row locked. Image bytes sit behind a `Storage` protocol with a local-disk implementation. Public listing is keyset-paginated on `(sort column, id)`.

**Tech Stack:** As Plan 2, plus Pillow.

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md` §7 (Tour, TourImage, TourDate), §8 (tour states), §10 (404 for foreign objects), §11 (listing), §13 (images, audit), §19.4–19.7. Endpoint and field lists: `docs/reference/Tour_Package_Marketplace_MVP.md` §4–§6.

## Global Constraints

- Plan 1 and Plan 2 Global Constraints still apply.
- Provider mutations need an `approved` provider. Provider reads need only role `provider`, so a suspended provider can still see their data.
- Another provider's tour, date or image returns `404 NOT_FOUND`.
- Tour fields and images are editable only in `draft`, `rejected`, `unpublished`; otherwise `409 TOUR_NOT_EDITABLE`. Dates can be managed in every state except `hidden` and `archived`.
- Transitions are exactly those in spec §8. Anything else is `409 INVALID_STATE_TRANSITION`. Each is audited in the same transaction.
- Currency is always `USD`. Prices are `NUMERIC(10,2)`, above 0, and are JSON strings in responses (`"49.90"`) **[call]**.
- "Today" is the current UTC date.
- Images: JPEG/PNG/WebP detected from content, at most 5 MB, at most 10 per tour, re-encoded, EXIF removed, random storage keys.
- Public endpoints return only `published` tours of `approved` providers and never a provider's email or phone.

### Calls made here

- A draft needs only a `title`; completeness is checked on submit (`422 TOUR_INCOMPLETE`, `details.missing` lists field names). Required: `short_description`, `description`, `category_id`, `destination_id`, `duration_days`, `price_per_person`, `max_group_size`, `meeting_point`, an active category and destination, and one image. `included_items`, `excluded_items` and `cancellation_policy` are optional.
- Tour slugs are `slugify(title)` + `-` + 6 random hex characters, so two providers can use the same title. A title with no ASCII letters gets `tour-xxxxxx`. The slug follows the title until first publication, then never changes.
- `published_at` is set on first publication only, so unpublishing and resubmitting can't bump a tour to the top of "newest".
- Leaving `published` clears `is_featured`. Only a published tour can be featured.
- Approving a tour requires its provider to be approved (`409 PROVIDER_NOT_APPROVED`).
- All images are stored as WebP, longest side at most 2048 px.
- Added endpoints: `GET /provider/tours/{id}/dates`, `GET /admin/tours/{id}`.
- Deferred: `GET /tours/{id}/reviews` goes with reviews (Plan 5). The S3 storage implementation goes with deploy (Plan 6). Seed data for bookings and reviews is added by the plans that build them.

## Review Focus

1. **Suspending a provider while an admin approves their tour:** the tour must never end up public. Approve locks the provider row before the tour row, as suspend does. Task 4.
2. **Hostile text input:** a NUL character in any string returns 422, not 500, and `%`/`_` in `q` are literal. Tasks 1 and 5.
3. **Tampered listing cursors** (wrong sort, NaN or huge numbers, bad dates) return `422 INVALID_CURSOR`. Task 5.
4. **Fake or hostile image files:** text renamed to .jpg, a truncated JPEG, or a huge-dimension image return a clean 4xx. Task 3.
5. **Ties when sorting:** many tours with equal price or rating page without gaps or repeats. Task 5.

---

## File Structure

```text
backend/app/core/clock.py                utc_today()
backend/app/core/storage.py              Storage protocol, LocalStorage, StorageDep
backend/app/core/images.py               process_image(): verify, resize, re-encode
backend/app/modules/tours/models.py      Tour, TourImage, TourDate, enums
backend/app/modules/tours/schemas.py     request and response DTOs
backend/app/modules/tours/states.py      transition table
backend/app/modules/tours/repository.py  SQL, including the public search query
backend/app/modules/tours/service.py     provider side: tours, images, dates
backend/app/modules/tours/moderation.py  admin side, plus the suspension cascade
backend/app/modules/tours/browse.py      public listing and detail
backend/app/modules/tours/router.py      provider_router, admin_router, public_router
backend/migrations/versions/0004_tours.py
backend/scripts/seed.py
```

### Task 1: Tour model and provider CRUD

**Files:** create the `tours` module (models, schemas, states, repository, service, router), `core/clock.py`, migration `0004`; modify `core/schemas.py`, `main.py`, `models_registry.py`, `tests/factories.py`. Tests: `tests/integration/test_provider_tours.py`, `tests/security/test_provider_access.py`.

**Interfaces (produces):**
- `TourStatus`: draft, pending_review, published, rejected, unpublished, hidden, archived. `TourDateStatus`: open, closed.
- `Tour.provider_id` references `provider_profiles.id`. Check constraints: currency, positive price/duration/group size, and completeness when `pending_review` or `published`.
- `TourRepository.get(tour_id, *, provider_id=None, for_update=False) -> Tour | None` with category, destination, provider and images loaded.
- `TourService.create(user, data)`, `.list_own(user, status, params)`, `.get_own(user, id)`, `.update(user, id, data)`, `.delete(user, id)`.
- `make_tour(session, provider, *, status, **fields)` and `make_catalog(session)` factories.
- `RequestModel` rejects NUL characters in any string field.

- [ ] **Step 1: Failing tests:** create with only a title → 201 draft with slug `luxor-day-tour-xxxxxx`; non-ASCII title → `tour-xxxxxx`; `status`, `provider_id`, `is_featured` in the body → 422; price `0`, `-1`, `10.999` → 422; unknown or inactive category → 422 `INVALID_CATEGORY` (same for destination); list is own tours only, filterable, paginated; foreign tour GET/PATCH/DELETE → 404; PATCH a published tour → 409 `TOUR_NOT_EDITABLE`; PATCH title on a draft changes the slug and on a previously published tour does not; DELETE a draft → 204, anything else → 409; pending provider create → 403 `PROVIDER_NOT_APPROVED`; suspended provider can list but not create; NUL in title → 422. Access test: every `/provider/*` route gives 403 to travelers and admins and 401 to anonymous callers.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the suite and `alembic check`; expect PASS.
- [ ] **Step 5: Commit:** `feat: add tours with provider CRUD`

### Task 2: Tour dates

**Files:** modify the `tours` module. Test: `tests/integration/test_tour_dates.py`.

**Interfaces (produces):** `POST` and `GET /provider/tours/{id}/dates`, `PATCH /provider/tour-dates/{id}`; `TourDateOut{id, tour_id, date, capacity, reserved_capacity, available_capacity, status}`.

- [ ] **Step 1: Failing tests:** add a date → 201 with `available_capacity == capacity`; today allowed, yesterday → 422 `DATE_IN_PAST`; duplicate → 409 `TOUR_DATE_EXISTS`, also when the pre-check is bypassed; capacity 0 → 422; capacity below reserved → 409 `CAPACITY_BELOW_RESERVED`; close and reopen; allowed on a published tour; 409 on hidden and archived; foreign date → 404.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add tour dates`

### Task 3: Tour images

**Files:** create `core/storage.py`, `core/images.py`; modify `config.py` (`media_root="uploads"`, `media_base_url="http://localhost:8000/media"`), `main.py` (serve `/media`), `middleware.py` (image path limit 5 MB plus 64 KB of multipart overhead). Tests: `tests/unit/test_images.py`, `tests/integration/test_tour_images.py`.

**Interfaces (produces):** `process_image(data: bytes) -> bytes` raising `AppError` 415 `UNSUPPORTED_MEDIA_TYPE`, or 422 `IMAGE_TOO_LARGE` above 40 megapixels; `Storage.save/delete/url`; `POST /provider/tours/{id}/images`, `DELETE .../images/{image_id}`, `PATCH .../images/order` with `{"image_ids": [...]}`.

- [ ] **Step 1: Failing tests:** JPEG, PNG and WebP become WebP; EXIF is gone; a 4000 px image shrinks to 2048; text, GIF and truncated files → 415; over 40 MP → 422; upload returns a URL that serves the file; the 11th image → 409 `TOO_MANY_IMAGES`; over 5 MB → 413; delete removes the file; reorder changes the order; a list that isn't exactly the tour's images → 422 `INVALID_IMAGE_ORDER`; published tour → 409; foreign tour → 404; deleting a draft removes its files.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add tour images`

### Task 4: Review workflow and moderation

**Files:** create `moderation.py`; modify `states.py`, `router.py`, `providers/service.py`. Tests: `tests/unit/test_tour_states.py`, `tests/integration/test_tour_moderation.py`, `tests/integration/test_suspension_race.py`.

**Interfaces (produces):** `POST /provider/tours/{id}/submit-review|unpublish`; `GET /admin/tours?status=&provider_id=`, `GET /admin/tours/{id}`, `POST /admin/tours/{id}/approve|reject|hide|restore|archive|feature|unfeature`. Audit actions `tour.<past tense>`. `unpublish_provider_tours(session, provider_id) -> int` is called by `ProviderService.on_suspended`; the suspend audit event records `tours_unpublished`.

- [ ] **Step 1: Failing tests:** the full transition matrix, every action × every status; submit an incomplete tour → 422 with the exact missing list; submit with a category deactivated since → 422; the whole path draft → submit → reject (reason visible to the provider) → edit → submit (reason cleared) → approve; `published_at` unchanged on re-approval; a provider can't resubmit a hidden tour; approve for a suspended provider → 409; suspension unpublishes published tours only and clears featured; audit rows; suspend and approve running at once on separate connections never leave a published tour.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add tour review workflow and moderation`

### Task 5: Public browsing

**Files:** create `browse.py`; modify `repository.py`, `router.py`. Tests: `tests/integration/test_public_tours.py`.

**Interfaces (produces):** `GET /tours` (`q`, `destination`, `category`, `min_price`, `max_price`, `min_duration`, `max_duration`, `min_rating`, `featured`, `sort`, `limit`, `cursor`), `GET /tours/{id}`, `GET /tours/{id}/dates`.

- [ ] **Step 1: Failing tests:** only published tours of approved providers, in list, detail (404) and dates (404); `q` matches title or destination, case-insensitive, `%` and `_` literal; each filter; all five sorts; paging every sort through tied values without gaps or repeats; cursor from another sort, NaN, huge and garbage values → 422 `INVALID_CURSOR`; detail has no email or phone; dates list only open dates from today, in order.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5: Commit:** `feat: add public tour browsing`

### Task 6: Seed data

**Files:** create `scripts/seed.py`; modify `backend/README.md`. Test: `tests/integration/test_seed.py`.

**Interfaces (produces):** `seed(session, storage, password) -> dict[str, int]` (idempotent); CLI refuses unless `ENVIRONMENT` is `local` or `test`.

- [ ] **Step 1: Failing tests:** seeding gives categories, destinations, an approved and a pending provider, a traveler and at least 10 tours in mixed states with images and future dates; a second run adds nothing; `staging` and `production` are refused.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Regenerate `docs/openapi.json`; run the suite, ruff and mypy; expect PASS.
- [ ] **Step 5: Commit:** `feat: add local seed data`

## Done when

CI is green, the contract is regenerated, every Review Focus line has a passing test, and the whole path (create, image, date, submit, approve, browse) works through a running server.
