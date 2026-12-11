# Backend Plan 2: Catalog and Providers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Categories and destinations (public lists + admin management), provider profile self-service, and admin provider approval/rejection/suspension. Every admin change is recorded as an audit event.

**Architecture:** Same layering as Plan 1. This plan adds these shared pieces to `app/core`: keyset cursor pagination, slugs and an admin dependency. It also adds an `audit` module whose `record()` call writes inside the caller's transaction.

**Tech Stack:** As Plan 1 (no new runtime dependencies).

**Spec:** `docs/superpowers/specs/2026-12-11-backend-mvp-design.md`. Relevant sections:
- §7: Category, Destination, ProviderProfile, AuditEvent
- §8: provider approval state machine
- §10: authorization
- §11: pagination
- §13: audit events
- §19.4: suspension cascade

## Global Constraints

- Everything in Plan 1's Global Constraints still applies.
- Admin endpoints live under `/api/v1/admin/...` and require role `admin`. Anyone else gets `403 FORBIDDEN`, and anonymous callers get `401`.
- Provider endpoints live under `/api/v1/provider/...` and require role `provider`.
- Audit events are written in the same transaction as the change they describe. Each one records `actor_id`, `action`, `entity_type`, `entity_id`, `metadata` (JSONB), `ip_address` and `request_id`.
- **Slugs:**
  - Lowercase ASCII `[a-z0-9]+(-[a-z0-9]+)*`, at most 80 characters.
  - Derived from the name when they're omitted.
  - A duplicate slug returns `409 SLUG_TAKEN`.
- **Category/destination status** is `active` or `inactive`. Public lists show only `active` ones, sorted by name.
- **Destination `country_code`** is ISO 3166-1 alpha-2, two uppercase letters. Input is upper-cased **[call]**.
- **Cursor pagination:**
  - `limit` defaults to 20 and is capped at 100.
  - The cursor is opaque base64url JSON.
  - Responses look like `{"items": [...], "page": {"limit", "next_cursor", "prev_cursor": null}}`.
  - An invalid cursor returns `422 INVALID_CURSOR`.
- **Provider transitions:**
  - `pending→approved`
  - `pending→rejected` (reason required, 1–1000 characters)
  - `rejected→pending` (resubmit)
  - `approved→suspended`
  - `suspended→approved`

  Anything else returns `409 INVALID_STATE_TRANSITION`. The suspension cascade to tours and bookings is added by Plans 3 and 4.
- **Provider self-service:** a `suspended` provider can read their profile but gets `403 PROVIDER_SUSPENDED` on any change.

## Review Focus

1. **Slug collisions from different names:** "Desert Safari" and "desert-safari!" both give `desert-safari`. The second create must return `409 SLUG_TAKEN`, not a 500 from IntegrityError. Tested in Task 2.
2. **Inactive catalog items:** they must disappear from public lists but stay visible in admin lists. Tested in Task 2.
3. **Non-admin access:** a provider or traveler calling any `/admin/*` route gets 403, and anonymous callers get 401. A parametrized test over all admin routes, in Task 4.
4. **Rejected providers resubmitting:** this must clear `rejection_reason`. Approving an already-approved provider must return 409, not silently succeed. Tested in Tasks 3 and 4.
5. **A tampered or garbage cursor** must return `422 INVALID_CURSOR`, not 500. Tested in Task 1.

---

## File Structure

```text
backend/app/core/pagination.py           Cursor encode/decode, Page[T] schema, PageParams dependency
backend/app/core/slugs.py                slugify()
backend/app/core/deps.py                 + AdminUser, ProviderUser dependencies
backend/app/modules/audit/{models,service}.py
backend/app/modules/catalog/{models,schemas,repository,service,router}.py
backend/app/modules/providers/{schemas,repository,service,router}.py   (model stays in users/models.py)
backend/migrations/versions/0003_catalog_audit.py
```

---

### Task 1: Pagination, slugs and the audit recorder

**Files:**
- Create: `app/core/pagination.py`, `app/core/slugs.py`, `app/modules/audit/models.py`, `app/modules/audit/service.py`, `migrations/versions/0003_catalog_audit.py` (audit table only; Task 2 adds the catalog tables to the same revision)
- Create tests: `tests/unit/test_pagination.py`, `tests/unit/test_slugs.py`, `tests/integration/test_audit.py`

**Interfaces:**
- Produces:
  - `encode_cursor(values: dict[str, Any]) -> str` and `decode_cursor(cursor: str) -> dict[str, Any]`. Decoding raises `UnprocessableError("INVALID_CURSOR", ...)`.
  - `class PageInfo(BaseModel): limit: int; next_cursor: str | None; prev_cursor: None = None`
  - `class Page(BaseModel, Generic[T]): items: list[T]; page: PageInfo`
  - `PageParams` dependency (`limit: int = Query(20, ge=1, le=100)`, `cursor: str | None = None`)
  - `slugify(text: str) -> str`: NFKD normalization, ASCII only, non-alphanumeric runs become `-`, trimmed, at most 80 characters. Raises `ValueError` if the result is empty.
  - `AuditEvent` model with an index on `(entity_type, entity_id)` and one on `created_at`
  - `async def record_audit(session, *, actor_id: UUID | None, action: str, entity_type: str, entity_id: UUID, metadata: dict | None = None, request: Request | None = None) -> AuditEvent`. It adds and flushes, but never commits. IP comes from `request.client.host` and the request ID from `request_id_ctx`.

- [ ] **Step 1: Write failing tests:**
  - `encode_cursor` then `decode_cursor` round-trips
  - `decode_cursor("not-base64!!")` raises with code `INVALID_CURSOR`
  - `decode_cursor(base64 of "[1,2]")`, a non-dict, raises `INVALID_CURSOR`
  - `slugify("Desert Safari") == "desert-safari"`
  - `slugify("  Café   Paris!! ") == "cafe-paris"`
  - `slugify("a"*200)` has length 80 and no trailing `-`
  - `slugify("!!!")` raises `ValueError`
  - `record_audit` with `actor_id` and metadata `{"from": "pending", "to": "approved"}` stores the row, and `request_id` is copied from `request_id_ctx`
- [ ] **Step 2:** Run the tests. Expected: FAIL (modules missing).
- [ ] **Step 3:** Implement. Write migration `0003` by hand: the `audit_events` table (`metadata` column name `metadata`, mapped to attribute `metadata_`).
- [ ] **Step 4:** Run the tests, then `alembic check`. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add cursor pagination, slugs and audit recorder`

### Task 2: Categories and destinations

**Files:**
- Create: `app/modules/catalog/*`
- Modify: `migrations/versions/0003_catalog_audit.py`, `app/models_registry.py`, `app/main.py`, `app/core/deps.py`
- Create tests: `tests/integration/test_catalog_public.py`, `tests/integration/test_catalog_admin.py`

**Interfaces:**
- Produces:
  - `CatalogStatus(StrEnum)`: `active`, `inactive` (PG enum `catalog_status`)
  - `Category`: `id`, `name` (1–80, unique case-insensitive), `slug` (unique), `description` (≤ 2000, nullable), `status`, timestamps
  - `Destination`: `id`, `name` (1–120), `country_code` (char 2), `slug` (unique), `description`, `status`, timestamps
  - DTOs:
    - `CategoryOut{id, name, slug, description, status}`
    - `DestinationOut{id, name, country_code, slug, description, status}`
    - `CategoryCreate{name, slug?, description?}`
    - `CategoryUpdate{name?, slug?, description?, status?}`
    - Destination create/update equivalents, plus `country_code`
  - `AdminUser = Annotated[User, Depends(require_roles(UserRole.admin))]` in `deps.py`
  - `CatalogService.get_active_category_by_id(id) -> Category | None` and `get_active_destination_by_id(id) -> Destination | None`, used by Plan 3
  - Routes:
    - `GET /api/v1/categories` and `GET /api/v1/destinations` (public, active only, sorted by name, not paginated **[call]**: small reference lists)
    - `GET /api/v1/admin/categories` and `GET /api/v1/admin/destinations` (all, optional `status` filter)
    - `POST /api/v1/admin/categories` and `POST /api/v1/admin/destinations` (201)
    - `PATCH /api/v1/admin/categories/{id}` and `PATCH /api/v1/admin/destinations/{id}`
  - Audit actions: `category.created`, `category.updated`, `destination.created`, `destination.updated`. Update metadata records `changes` as `{field: [old, new]}`.

- [ ] **Step 1: Write failing tests:**
  - **public:** an anonymous user sees only active categories, sorted by name. The same holds for destinations.
  - **admin create:** returns 201 with an auto slug, and writes 1 audit event `category.created` with `actor_id` = the admin.
  - **explicit slug:** creating with `"slug":"Bad Slug"` returns 422. Valid explicit slugs are kept.
  - **duplicates:** a second create giving the same slug returns 409 `SLUG_TAKEN`. A duplicate name with different case returns 409 `NAME_TAKEN`.
  - **PATCH:** setting status to `inactive` hides the item from the public list but not the admin list. An audit `category.updated` records `changes.status == ["active","inactive"]`.
  - **PATCH on an unknown id** returns 404.
  - **destination `country_code`:** `"eg"` is stored as `"EG"`; `"EGY"` returns 422.
  - **access:** a traveler calling admin create gets 403, and an anonymous caller gets 401.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The service checks name and slug uniqueness before insert, and also maps `IntegrityError` to the matching 409 (race safety). Add the tables to migration `0003`. Indexes: unique `lower(name)` on categories, unique `slug` on both tables.
- [ ] **Step 4:** Run the tests, then `alembic check`. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add categories and destinations`

### Task 3: Provider self-service profile

**Files:**
- Create: `app/modules/providers/{schemas,repository,service,router}.py`, `tests/integration/test_provider_profile.py`
- Modify: `app/core/deps.py`, `app/main.py`

**Interfaces:**
- Produces:
  - `ProviderUser = Annotated[User, Depends(require_roles(UserRole.provider))]`
  - `ApprovedProvider` dependency: a `ProviderUser` whose profile is `approved`. Otherwise it raises `ForbiddenError("PROVIDER_NOT_APPROVED", ...)`, or `PROVIDER_SUSPENDED` when the profile is suspended. Plan 3 uses it.
  - `ProviderProfileOut{id, business_name, description, phone, location, contact_email, logo_url, approval_status, rejection_reason, created_at, updated_at}`
  - `ProviderProfileUpdate{business_name?, description?, phone?, location?, contact_email?: EmailStr, logo_url?: HttpUrl (https only)}`
  - Routes:
    - `GET /api/v1/provider/profile`
    - `PATCH /api/v1/provider/profile`
    - `POST /api/v1/provider/profile/resubmit` → 200 `ProviderProfileOut`

- [ ] **Step 1: Write failing tests:**
  - a provider GETs their own profile
  - a traveler GETs → 403
  - PATCH updates fields; `approval_status` in the body → 422
  - a suspended provider PATCHing → 403 `PROVIDER_SUSPENDED`
  - a `logo_url` of `http://...` → 422
  - resubmit while `rejected` → `pending` with `rejection_reason` cleared
  - resubmit while `pending` or `approved` → 409 `INVALID_STATE_TRANSITION`
  - `ApprovedProvider` (via a test-only route) → 200 for approved, 403 `PROVIDER_NOT_APPROVED` for pending
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The transition table lives in `providers/service.py` as `ALLOWED: dict[ApprovalStatus, set[ApprovalStatus]]`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5: Commit:** `feat: add provider profile self-service`

### Task 4: Admin provider moderation

**Files:**
- Modify: `app/modules/providers/*`
- Create tests: `tests/integration/test_admin_providers.py`, `tests/security/test_admin_access.py`

**Interfaces:**
- Produces:
  - `AdminProviderOut`: `ProviderProfileOut` plus `user: {id, name, email, status}`
  - `RejectRequest{reason: str (1–1000, stripped)}`
  - Routes:
    - `GET /api/v1/admin/providers?approval_status=&limit=&cursor=` returns `Page[AdminProviderOut]`, newest first, keyset on `id` desc (UUIDv7 is time-ordered)
    - `POST /api/v1/admin/providers/{id}/approve`
    - `POST /api/v1/admin/providers/{id}/reject` (body `RejectRequest`)
    - `POST /api/v1/admin/providers/{id}/suspend`

    Each action returns `AdminProviderOut`.
  - Audit actions: `provider.approved`, `provider.rejected` (metadata includes `reason`), `provider.suspended`. All have metadata `{"from": old, "to": new}`.
  - `ProviderService.on_suspended(profile)`: a no-op hook that Plans 3 and 4 extend with the cascade.

- [ ] **Step 1: Write failing tests:**
  - **approve:** a pending provider → approved, plus an audit event. Approving it again → 409 `INVALID_STATE_TRANSITION`.
  - **reject:** with a reason → rejected and `rejection_reason` set. With no body → 422. With a blank reason → 422.
  - **suspend:** an approved provider → suspended, and a pending one → 409. A suspended provider can be approved again (reinstate).
  - **list:** 25 providers with `limit=10` gives 3 pages via `next_cursor`, with no duplicates or gaps, and the last page has `next_cursor = null`. The `approval_status=pending` filter works. A garbage cursor → 422 `INVALID_CURSOR`.
  - **unknown id** → 404.
  - **security:** parametrize over every `/api/v1/admin/*` route registered in the app (read from `app.routes`, with placeholder UUIDs in the paths). A traveler → 403, a provider → 403, anonymous → 401.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests, then regenerate `docs/openapi.json` and run the whole suite plus ruff and mypy. Expected: all pass.
- [ ] **Step 5: Commit:** `feat: add admin provider moderation with audit events`

---

## Done when

- CI is green, the OpenAPI contract is regenerated, and every Review Focus line has a passing test.
- Manually, through `/docs`, these all work:
  - an admin creates a category and a destination
  - a provider registers and sees `pending`
  - the admin approves them
  - the provider edits their profile
  - the admin suspends them, then reinstates them
