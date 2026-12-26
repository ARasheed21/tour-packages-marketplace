# Semantic Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking. If the superpowers plugin is not in the session, clone https://github.com/obra/superpowers and read the SKILL.md files.

**Status:** Ahmed approved the design with all six defaults on 2026-12-26. Nothing is built.

**Goal:** Visitors search tours with a sentence and get a ranked list that respects price, place and features, from a search core that other projects can reuse.

**Architecture:** `backend/app/search/` is the core. It knows texts, filters and ranking, and imports nothing from the app. `app/integrations/search.py` and `app/search_config.py` connect it to tours. Words and meaning numbers live in Neon (pgvector). Cloudflare Workers AI runs both models, and every step has a way to go on without it.

**Tech stack:** as before (Python 3.12, FastAPI, SQLAlchemy 2 async, Alembic, React, TanStack Query), plus the PostgreSQL extension `vector` 0.8 or later. No new Python or npm dependency.

**Spec:** Claude Doc "Semantic search service design", https://claude.ai/artifact/SgotZq4piyM4s6ygTMg3kz. SE1 copies its text to `docs/superpowers/specs/2026-12-26-semantic-search-design.md` and this plan to `docs/superpowers/plans/2026-12-26-semantic-search-plan.md`. Checked against main `08dfc0c` (latest migration 0034).

## Global constraints

- All constraints of the earlier plans still apply: layers, error envelope, UTC storage, `Decimal` money, no typed text in the audit log, generated files up to date.
- Free hosting without a card. Nothing here may need a paid plan.
- `app/search/` imports only the standard library, pydantic, SQLAlchemy, httpx and structlog. A boundary test enforces it.
- The AI never decides what is shown. Every result passes `allowed(filters)`, which reads the live tables in the same query.
- No AI call happens inside a database transaction, or while a request holds a connection.
- Price, status, places left and features are never copied into the index.
- The daily AI budget is 10,000 neurons: searches stop at 9,000, indexing at 10,000. The day changes at 00:00 UTC.
- A sentence is at most 200 characters. At most 10 new sentences a minute per address use AI.
- Sentences are kept 30 days, without who typed them. They are never written to a log or an analytics event.
- Lock order stays provider → tour → date → booking → payment. Search tables come last and are never locked before a tour.
- Two versions run side by side at each deploy: new columns are nullable, new response fields are optional.
- Backend commands run in `backend/`, website commands in `frontend/`. After API changes: `uv run python scripts/export_openapi.py`, `uv run python scripts/export_docs.py`, then `npm run api:types`.
- One PR and one new thread per phase. Then stop for Ahmed's test.

## The full review before every merge

Ahmed's standing rule: every new service, feature and bug fix gets a full code review. No phase is done without these steps:

- [ ] The whole suite, `ruff`, `mypy`, lint, type check, website tests and journeys pass.
- [ ] A fresh reviewer gets the diff, this plan, the spec and the Review focus below, using superpowers:requesting-code-review. It checks correctness, best practices, edge cases, locks and races, access to other people's data, migrations in both directions, query plans on a filled database, accessibility and missing tests.
- [ ] Every Critical and Important finding is fixed, starting with a test that fails. Minor ones are listed for Ahmed.
- [ ] The thread says what the review found and what was fixed. Unfixed security findings stay out of the public repository.
- [ ] CI is green, Ahmed says go, then merge.

## Review focus

1. **The AI is slow, down or out of budget in the middle of a search:** the visitor still gets an answer within the time limits, and that weaker answer is not kept by the edge (SE3.4, SE3.5).
2. **A sentence whose numbers are not a dollar price**, such as "5,000 EGP", "for 4 people", "2 days" or Arabic digits "٢٠٠": no wrong price filter (SE2.2).
3. **A tour is hidden, or its provider suspended, while it is in the index:** it is gone from the next answer (SE3.1).
4. **A sentence with nothing left to look for**, such as "under $50", or only common words, or only an emoji: a sensible list, not an error (SE3.1, SE3.4).
5. **A tour is approved while Cloudflare is down, or the budget is used up:** it is found by its words at once and by meaning later, without anyone doing anything (SE2.5).

---

# Phase SE1: tour features (`feat/search-1-features`, migration 0035)

Useful without any AI. Nothing here touches pgvector.

### SE1.1 The list, the table and one module

**Files:** create `app/tour_features.py`, `app/modules/tours/features.py`, `migrations/versions/0035_tour_features.py`, `tests/integration/test_tour_features.py`, `tests/integration/test_tour_features_migration.py`; modify `app/modules/tours/models.py`, `app/modules/tours/repository.py` (`WITH_RELATIONS`).

**Interfaces, produces:**

```python
# app/tour_features.py
@dataclass(frozen=True)
class Feature:
    key: str                 # stored; never changes once used
    label: str
    group: Literal["transport", "audience", "comfort", "guide"]
    words: tuple[str, ...]   # other ways to say it, for the search phases
FEATURES: tuple[Feature, ...]
FEATURE_KEYS: frozenset[str]

# tours/models.py
class TourFeature:           # tour_features: tour_id (cascade), feature String(40), offered bool; pk (tour_id, feature)
Tour.features: Mapped[list[TourFeature]]   # lazy="raise", loaded by WITH_RELATIONS with selectinload

# tours/features.py
def answers(tour: Tour) -> dict[str, bool]                       # only keys that are still in FEATURE_KEYS
async def save_answers(session, tour: Tour, new: Mapping[str, bool]) -> dict[str, list[bool | None]]
    # caller holds the tour's lock; replaces all answers; returns {key: [old, new]} of what changed
def confirmed(features: Collection[str]) -> ColumnElement[bool]     # every one of them answered yes
def not_refused(features: Collection[str]) -> ColumnElement[bool]   # none of them answered no
def confirmed_count(features: Collection[str]) -> ColumnElement[int]
```

The 15 features, by group:

| Group | Keys |
|---|---|
| `transport` | `hotel_pickup`, `hotel_dropoff`, `airport_pickup`, `air_conditioned` |
| `audience` | `family_friendly`, `good_for_seniors`, `beginner_friendly`, `solo_travelers`, `pets_allowed` |
| `comfort` | `wheelchair_accessible`, `little_walking`, `toilets_on_the_way` |
| `guide` | `private_tour`, `english_guide`, `arabic_guide` |

Labels: "Hotel pickup", "Hotel drop-off", "Airport pickup", "Air-conditioned vehicle", "Family-friendly", "Good for seniors", "Beginner-friendly", "Solo travelers welcome", "Pets allowed", "Wheelchair accessible", "Little walking", "Toilets on the way", "Private tour", "English-speaking guide", "Arabic-speaking guide".

- Index `ix_tour_features_feature_offered_tour_id` on `(feature, offered, tour_id)`. No database check on `feature`, so adding one needs no migration.
- What a tour includes (meals, entrance fees) is not a feature. It stays in `included_items`, and SE2 puts it into the searched text.

- [ ] **Step 1: Write the failing tests:**

```python
def test_keys_are_unique_and_fit_the_column            # len(FEATURES) == 15 == len(FEATURE_KEYS); all <= 40 chars
async def test_answers_are_replaced_as_a_whole          # {a: True, b: False} then {a: False} -> {a: False}
async def test_saving_returns_only_what_changed         # -> {"a": [True, False], "b": [False, None]}
async def test_an_answer_for_a_retired_feature_is_ignored   # row "old_one" in the table -> not in answers()
async def test_confirmed_needs_every_feature            # tour with a yes, b unanswered: confirmed([a]) yes, confirmed([a, b]) no
async def test_not_refused_keeps_the_unanswered         # unanswered -> kept, no -> dropped
async def test_deleting_a_tour_deletes_its_answers
```

- [ ] **Step 2:** `uv run pytest tests/integration/test_tour_features.py -q`. Expected: import error for `app.tour_features`.
- [ ] **Step 3:** Write the migration, model and module. The migration test goes up, down and up again on a database with tours.
- [ ] **Step 4:** Run both files and `test_outbox.py::test_models_match_the_migrations`. Expected: pass. Commit `Add tour features`.

### SE1.2 Providers answer them

**Files:** modify `app/modules/tours/{service,schemas,router}.py`, `scripts/access_matrix.py`; test `tests/integration/test_tour_features_api.py`.

**Interfaces, produces:** `PUT /api/v1/provider/tours/{tour_id}/features` with `TourFeaturesChoice(answers: dict[str, bool])` → `TourOut`; `TourService.set_features(user, tour_id, answers) -> Tour`; `TourOut.features: dict[str, bool]` (default `{}`), which `AdminTourOut` inherits.

- Allowed in the states of `LIVE_CHANGES`, like the price, without a new approval. It works like `choose_policy`: lock with `get_own(for_update=True)`, save, audit, commit, reload.
- Audit entry `tour.features_changed` with the changed keys as `changes`. No entry when nothing changed.
- `_values()` in `schemas.py` copies every field by name, so pass `"features"` to it as one of `others` and fill it from `answers(tour)`. The same goes for `PublicTourOut` in SE1.3.
- An unknown key is a normal 422 that names it. At most 15 answers fit, because each key counts once.

- [ ] **Step 1: Write the failing tests:** a live tour changes at once and stays published; a tour that waits for review gets 409 `TOUR_NOT_EDITABLE`; another provider's tour gets 404; an unknown key gets 422; the same answers twice write one audit entry; two requests at once leave one complete set, not a mix.
- [ ] **Step 2:** Run the file. Expected: 404 for the route.
- [ ] **Step 3:** Implement. Add the route to the access matrix and export the generated files.
- [ ] **Step 4:** Run the file, `tests/contract` and `test_tour_locks.py`. Expected: pass. Commit `Let providers answer tour features`.

### SE1.3 Visitors see and filter them

**Files:** modify `app/modules/tours/{browse,schemas,router}.py`; test `tests/integration/test_public_tours.py`.

**Interfaces, produces:** `GET /api/v1/tour-features` → `list[TourFeatureOut(key, label, group)]` in the order of `FEATURES`, with `cache_public()`; `PublicTourOut.features: list[str]` (confirmed keys, default `[]`); `TourSearch.features: list[Literal keys]` (repeatable query parameter, at most 15, duplicates removed).

- In this list a feature filter means **confirmed yes**. The visitor picked an exact filter and an exact sort order, so there is no room for "not confirmed". Search by sentence (SE3) also shows unanswered tours, lower.
- A "no" or no answer never appears on the public page.

- [ ] **Step 1: Write the failing tests:** two features need both; unanswered and "no" are left out; features combine with `month` and `max_price`; paging with a feature filter neither skips nor repeats; `features=unknown` gets 422; the public page never shows a "no".
- [ ] **Step 2:** Run the file. Expected: the new tests fail.
- [ ] **Step 3:** Implement with `confirmed()` in `TourBrowser._filter`.
- [ ] **Step 4:** Run the file and `tests/contract`. Expected: pass. Commit `Filter tours by feature`.

### SE1.4 The website

**Files:** create `src/features/provider/tours/TourFeatures.tsx`, `src/features/tours/components/Features.tsx`, `e2e/features.journey.ts`; modify `src/features/provider/tours/OwnTourPage.tsx`, `src/features/provider/api.ts`, `src/features/tours/{api,search}.ts`, `src/features/tours/TourPage.tsx`, `src/features/tours/components/{FilterPanel,ActiveFilters}.tsx`, the admin tour review page; tests beside them.

- **Provider:** a "Features" section on the tour's page, next to price and cancellation, also while live. Each feature has three choices: "Yes", "No", "Not answered". They sit in four fieldsets: "Transport", "Who it suits", "Access and comfort", "Group and guide". One "Save features" button. Text: "Travelers can filter by these. Leave out what you are not sure about."
- **Tour page:** a "Good to know" section with the confirmed ones, above "Included". No section when there are none.
- **Tour list:** checkboxes in the filter panel, repeated `features` in the address, one chip each. Unknown values in the address are ignored, like the other filters.
- **Admin:** the review page shows yes and no answers, so a wrong claim can be rejected.

- [ ] **Step 1: Write the failing tests:** radio groups work with the keyboard and have names; saving sends only answered features; a failed save keeps the choices; `readFilters`/`writeFilters` keep features in both directions; removing a chip removes one feature only.
- [ ] **Step 2:** `npm test -- TourFeatures search ToursPage`. Expected: the new tests fail.
- [ ] **Step 3:** Implement. The journey: a provider answers two features on a live tour, a visitor filters by both and finds it.
- [ ] **Step 4:** Unit tests, lint, type check and `npm run test:journeys`. Expected: pass. Commit `Show tour features on the website`.

### SE1.5 Finish

- [ ] Copy the spec and plan into the repository. Write ADR 16 "Tour features" (three answers, list in code, live changes without approval) and add the sample answers to `scripts/seed.py`.
- [ ] Full review, PR, CI, Ahmed's go, merge.
- [ ] **Ahmed's test:** on a live tour, answer "Hotel pickup: yes" and "Pets allowed: no". The tour page shows only the first. Filter the list by hotel pickup and find it.

---

# Phase SE2: the core and the index (`feat/search-2-core`, migration 0036)

Nothing visible changes. **It stops after SE2.3 and shows Ahmed the model comparison** before any table is made.

### SE2.0 Before the migration can go live

These have to be done first, in this order:

- [ ] **Backup:** in the private repository `tour-packages-backups`, `.github/workflows/backup.yml`, change `image: postgres:17` to `image: pgvector/pgvector:pg17`. Run it by hand and see it pass. Without this the daily test restore fails from the first night, because the plain image has no `vector` extension. Ahmed does it, or gives Claude access to that repository.
- [ ] **AI key:** Ahmed makes a Workers AI token (Cloudflare → AI → Workers AI → Use REST API). It goes into Railway as `CLOUDFLARE_AI_TOKEN` with `CLOUDFLARE_ACCOUNT_ID`, and into the public repository's Actions secrets under the same names for SE2.3. It never goes into a chat.
- [ ] **Neon:** `CREATE EXTENSION IF NOT EXISTS vector` works on a scratch branch and `extversion` is 0.8.0 or later.

### SE2.1 PostgreSQL with pgvector everywhere

**Files:** modify `.github/workflows/ci.yml` (two `postgres:16` services to `pgvector/pgvector:pg16`, one `postgres:17` to `pgvector/pgvector:pg17`), `docker-compose.yml`, `infra/backup/private-repository/backup.yml`, `infra/backup/backup.sh`, `infra/backup/fingerprint.sql`, `docs/runbooks/{backups,deploy}.md`, `backend/README.md`.

- The backup leaves out the **contents** of `search_entries` and `search_answers`, in `backup.sh` and `fingerprint.sql` alike. The first can be rebuilt, the second holds what visitors typed.
- The README says how to get pgvector: build tag `v0.8.1` from source on Linux (Ubuntu 24.04's own package is 0.6 and has no `halfvec`), or on Windows use a free Neon branch as the development database.

- [ ] CI's `backup` job passes with the new images. Commit `Use PostgreSQL images with pgvector`.

### SE2.2 The core's vocabulary, the sentence reader and the AI client

**Files:** create `app/search/{__init__,types,ports,reading,prompt,cloudflare}.py`, `tests/unit/search/{test_reading,test_cloudflare}.py`; modify `tests/contract/test_boundaries.py`.

**Interfaces, produces:**

```python
# types.py
@dataclass(frozen=True)
class Choice: key: str; label: str; words: tuple[str, ...] = ()
@dataclass(frozen=True)
class Filter:
    name: str
    kind: Literal["at_most", "at_least", "one_of", "any_of", "lookup", "month"]
    hint: str                             # one line for the model
    choices: tuple[Choice, ...] = ()      # one_of, any_of
    units: tuple[str, ...] = ()           # "$", "usd", "dollars"
    other_units: tuple[str, ...] = ()     # "egp", "€", ...: such a number is never used
    named_only: bool = False              # only when the sentence holds one of the choice's words
@dataclass(frozen=True)
class Reading: filters: dict[str, Any]; words: str; ignored: tuple[str, ...] = ()
@dataclass(frozen=True)
class Document: doc_id: str; title: str; keywords: str; text: str
@dataclass(frozen=True)
class Model: name: str; neurons_in: float; neurons_out: float = 0.0     # per million tokens

# ports.py
class Embedder(Protocol):
    model: Model; dimensions: int
    async def embed(self, texts: Sequence[str], *, query: bool) -> list[list[float]]
class SentenceReader(Protocol):
    model: Model
    async def read(self, sentence: str, filters: Sequence[Filter], today: date) -> dict[str, Any]
class HttpClient(Protocol):               # ResilientClient fits
    async def request(self, method: str, url: str, *, safe: bool = False, **kwargs: Any) -> httpx.Response
class AIUnavailable(Exception): ...       # slow, down, refused, unreadable
class AIBudgetSpent(AIUnavailable): ...   # HTTP 429 with code 3036

# reading.py
def normalised(sentence: str) -> str      # NFKC, Arabic and Persian digits to 0-9, one space, trimmed, lower case
async def checked(raw: dict[str, Any], sentence: str, filters: Sequence[Filter],
                  resolve: Callable[[str, str], Awaitable[str | None]]) -> Reading
async def read_by_rules(sentence: str, filters: Sequence[Filter], resolve, today: date) -> Reading
```

- `checked` is the guard. It keeps only known filter names. A number counts only when it stands in the sentence and is not next to one of `other_units`; "1,000" and "1000" are the same. `one_of` and `any_of` values must be known keys. A `lookup` value goes through `resolve`, which returns the project's own key or None.
- `read_by_rules` needs no AI: "under/below/less than/up to/max N", "over/from/at least N", "N days", month names in English, and the words of choices and lookups. It returns the same `Reading`.
- `prompt.py` builds the instructions and JSON schema from the filters. The visitor's sentence is the only free text in it, as the user message.
- `cloudflare.py` posts to `https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}` with `safe=False` (no second try). It asks for JSON with `response_format` and also accepts an answer with text around the first JSON object, because not every model promises clean JSON. HTTP 429 with 3036 raises `AIBudgetSpent`, everything else `AIUnavailable`. Neither exception carries the sentence.

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("sentence, raw, want", [
    ("desert under $200", {"max_price": 200}, {"max_price": 200}),
    ("desert under ٢٠٠ دولار", {"max_price": 200}, {"max_price": 200}),
    ("desert trip", {"max_price": 200}, {}),                    # a number nobody typed
    ("under 5,000 EGP", {"max_price": 5000}, {}),               # another currency; "max_price" is in ignored
    ("tour for 4 people", {"max_price": 4, "group_size": 4}, {"group_size": 4}),   # unit says dollars, or no unit after "for"
    ("2 days in Luxor", {"max_days": 2, "destination": "Luxor"}, {"max_days": 2, "destination": "luxor"}),
    ("trip to Atlantis", {"destination": "Atlantis"}, {}),
    ("anything", {"status": "draft", "is_featured": True}, {}),
    ("with pickup", {"features": ["hotel_pickup", "free_beer"]}, {"features": ["hotel_pickup"]}),
])
async def test_only_what_the_sentence_says_is_kept
async def test_rules_read_the_example     # "A family-friendly desert tour under $200 with hotel pickup" ->
    # max_price 200, features [family_friendly, hotel_pickup], words == "desert"
async def test_ignore_your_rules_changes_nothing   # raw with extra keys and SQL text -> {} and no exception
async def test_an_answer_with_text_around_the_json_is_read
async def test_errors_never_hold_the_sentence
def test_the_core_imports_nothing_from_the_app     # in test_boundaries.py
```

- [ ] **Step 2:** `uv run pytest tests/unit/search tests/contract/test_boundaries.py -q`. Expected: import errors.
- [ ] **Step 3:** Implement. For "for 4 people": a price needs a money unit next to the number, or a price word ("under", "budget", "max") before it and no other noun after it.
- [ ] **Step 4:** Run again. Expected: pass. Commit `Add the search core's sentence reader`.

### SE2.3 Test searches, model comparison, and a stop

**Files:** create `app/search/quality.py`, `app/search_config.py`, `backend/tests/search_quality/{tours,searches,answers}.json`, `scripts/search_quality.py`, `.github/workflows/search-quality.yml`, `tests/unit/search/test_quality.py`.

**Interfaces, produces:**

```python
# search_config.py
FILTERS: tuple[Filter, ...]   # min_price, max_price, min_days, max_days, month, destination, category, group_size, min_rating, features
READER: Model; EMBEDDER: Model
SEARCH_LIMIT_NEURONS = 9_000; DAY_LIMIT_NEURONS = 10_000
IGNORED_WORDS = ("tour", "tours", "trip", "trips", "travel", "holiday")

# quality.py
def found_in_first(ranked: Sequence[str], right: Collection[str], n: int = 5) -> bool
def reading_is_right(got: Reading, want: dict[str, Any]) -> bool
```

- `category` has `named_only=True`, so "desert tour" is never narrowed to "Adventure" unless the visitor wrote it.
- 60 invented tours over at least 8 destinations, with features and prices. 50 searches, each with the right tours and the right filters, written down **before** any model runs. 10 are in Arabic, at least 5 have typing mistakes, 5 have no right answer.
- The workflow starts by hand only (`workflow_dispatch`), reads the two secrets, and uploads the result as a file. It never prints them. Why there: Claude's cloud sessions can't reach `api.cloudflare.com`.
- Compared: readers granite-4.0-h-micro, gemma-4-26b-a4b-it, llama-3.1-8b-instruct (check first that Cloudflare still offers them); embedders bge-m3, qwen3-embedding-0.6b, embeddinggemma-2 (this one needs its own prefixes for questions and documents). For each: share right, share right in Arabic, neurons per call, middle and 95th percentile time.
- The chosen models' real answers are saved in `answers.json`. All later tests use them, so CI needs no AI.

- [ ] Write the unit tests for the two measures, then the tool, then the data. Run the workflow.
- [ ] **STOP.** Show Ahmed the table and a recommendation. Go on only with a reader that is right for at least 90% of the sentences. If none is, propose the rules plus meaning search without a reading model.
- [ ] Commit `Add search quality tests and the chosen models`.

### SE2.4 Tables and the daily budget

**Files:** create `app/search/{tables,budget}.py`, `migrations/versions/0036_search.py`, `tests/integration/{test_search_migration,test_search_budget}.py`; modify `app/models_registry.py`.

**Interfaces, produces:**

```python
# tables.py
class HalfVec(UserDefinedType)            # halfvec(n); bound and read as text "[0.1,...]", which asyncpg accepts
def define_tables(metadata: MetaData, dimensions: int) -> SearchTables   # called by models_registry on Base.metadata
# budget.py
class Budget:
    def __init__(self, sessions, tables, search_limit: float, day_limit: float, clock)
    async def take(self, neurons: float, *, indexing: bool = False) -> bool   # one atomic statement; False: not allowed
    async def spent_for_today(self) -> None                                    # after AIBudgetSpent
    async def count(self, *, searches=0, without_ai=0, found_nothing=0) -> None
```

| Table | Columns |
|---|---|
| `search_entries` | `collection` String(40), `model` String(80), `doc_id` Text, `part` SmallInteger (these four are the key), `fingerprint` CHAR(32), `words` TSVECTOR, `embedding` halfvec(n) null (null: to do), `attempts` int, `next_try_at` timestamptz |
| `search_answers` | `key` CHAR(64) pk, `sentence` String(200), `reading` JSONB null, `embedding` halfvec(n) null, `results` int null, `hits` int, `created_at`, `last_used_at` |
| `search_usage` | `day` date pk, `neurons` numeric(10,2), `searches`, `without_ai`, `found_nothing` int |

- `n` is the chosen embedder's number of dimensions (1,024 for bge-m3).
- Indexes: GIN on `words`; partial `(next_try_at) WHERE embedding IS NULL`; `search_answers (created_at)`. **No vector index**: comparing 5,000 entries took about 24 ms in the design's test.
- Register `HalfVec` under `halfvec` in SQLAlchemy's PostgreSQL type names. Otherwise the model check still passes but prints a warning.
- The migration starts with `CREATE EXTENSION IF NOT EXISTS vector`.

- [ ] **Step 1: Write the failing tests:** migration up, down, up; models match the migrations; 50 `take(200)` at once with a limit of 9,000 allow exactly 45; indexing may still take after searches are stopped; a new UTC day starts at zero.
- [ ] **Step 2 to 4:** Run (fail), implement, run (pass). Commit `Add the search tables and the daily AI budget`.

### SE2.5 Keeping the index in step

**Files:** create `app/search/{indexing,texts}.py`, `app/integrations/search.py`, `tests/integration/test_search_index.py`; modify `app/main.py`, `app/modules/jobs/router.py`, `app/core/config.py`, `docs/runbooks/deploy.md`.

**Interfaces, produces:**

```python
# ports.py
class Source(Protocol):
    collection: str; language: str                       # PostgreSQL text search configuration, "english"
    def current(self) -> Select[tuple[str, str]]         # (doc_id, fingerprint) of what belongs in the index, worked out by the database
    async def documents(self, session, ids: Sequence[str]) -> list[Document]
    def allowed(self, filters: Mapping[str, Any]) -> Select[tuple[str]]   # ids that may be shown now, best default order first
    async def resolve(self, session, name: str, text: str) -> str | None
    def preferred(self, filters: Mapping[str, Any]) -> ColumnElement[int] | None   # how many wished-for features are confirmed
# texts.py
def parts(document: Document, size: int = 1_500, overlap: int = 150) -> list[str]   # characters; every part starts with the title
# indexing.py
class Index:
    async def mark(self, session, ids: Sequence[str]) -> int     # saves words, embedding stays null; no AI
    async def compare(self, sessions, limit: int = 50) -> int    # marks new and changed items, deletes the entries of gone ones
class EmbedStep:                                                  # a Worker step, name "search"
    async def run(self, sessions) -> StepResult
# integrations/search.py
class TourSource(Source); class TourApprovedIndexer; def search_context(settings, metrics) -> SearchContext
```

- **The database compares.** `current()` returns `md5(concat_ws(...))` over a version number, title, both descriptions, included items, destination and category name. `compare` joins that to `search_entries` in one query and fetches only what differs. Reading every tour's text every 30 minutes instead would use a large part of Neon's free 5 GB of traffic a month.
- `documents()` uses the same columns. `keywords` is title, destination and category (weight A and B), `text` the rest (weight C). `excluded_items` stay out: "Not included: lunch" must not be found by "lunch".
- `TourApprovedIndexer` only calls `mark`, in its own savepoint, and catches every error, like `AnalyticsSubscriber`. All subscribers of an event share one savepoint, so an error would delay the approval email.
- `EmbedStep`: claim up to 16 entries with `FOR UPDATE SKIP LOCKED` by moving `next_try_at` 5 minutes on, commit, take budget, ask the AI, then save **only where the fingerprint is still the same**. On failure `next_try_at` follows `backoff_delay`. Without budget: next UTC midnight. The worker sleeps when that is more than 15 minutes away, and the 30-minute jobs wake it.
- New jobs before the analytics ones: `search_compare` (every run) and `search_cleanup` (answers older than 30 days, usage older than 400).
- Settings: `SEARCH_AI` (`off` by default, `on`), `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_AI_TOKEN` (secret). `on` without the other two stops the start with a clear message. With `off`, words are still indexed.
- To change the embedder later: `EMBEDDERS` in the config is a list. The first is used for searching, the others are only filled. Swap the order when `search_entries` has no null left for the new one. Another number of dimensions needs a migration.

- [ ] **Step 1: Write the failing tests:**

```python
async def test_an_approved_tour_has_its_words_at_once_and_meaning_after_the_worker
async def test_an_ai_that_is_down_does_not_touch_the_approval_or_its_email
async def test_the_entry_is_embedded_when_the_ai_is_back          # clock moved past next_try_at
async def test_without_budget_it_waits_for_midnight_utc
async def test_every_text_column_changes_the_fingerprint          # parametrized over the columns, and a renamed destination
async def test_nothing_changed_means_no_ai_call_and_no_text_read
async def test_an_unpublished_tour_leaves_the_index
async def test_a_text_that_changed_during_the_ai_call_is_not_saved
async def test_two_workers_never_embed_the_same_entry
def test_parts_cover_a_20000_character_text_without_cutting_words
```

- [ ] **Step 2 to 4:** Run (fail), implement, run (pass), then `test_tick.py`, `test_relay.py` and `test_worker.py`. Commit `Keep the search index in step with the tours`.

### SE2.6 Finish

- [ ] ADR 17 "Search core" and `docs/search/README.md` (how it works, how another project uses it, how to change a model). Full review, PR, CI.
- [ ] Merge only after the backup image change is confirmed. After the deploy, set `SEARCH_AI=on`, run the jobs once, and check that no entry is left without meaning numbers and the next daily backup passes.
- [ ] **Ahmed's test:** approve a tour. In Cloudflare → Workers AI, a small use appears. Nothing on the website changes.

---

# Phase SE3: search answers (`feat/search-3-answers`, no migration expected)

### SE3.1 The two lists

**Files:** create `app/search/lists.py`, `tests/integration/test_search_lists.py`.

**Interfaces, produces:** `async def by_words(session, source, tables, model, words: str, filters, limit=50) -> list[Hit]`, `async def by_meaning(session, source, tables, model, vector, filters, limit=50) -> list[Hit]`, `async def allowed_only(session, source, filters, limit=50) -> list[Hit]`; `Hit(doc_id: str, score: float, preferred: int)`.

- All three contain `doc_id IN (allowed(filters))`, so visibility and price are checked in the same statement.
- Words are joined with **or**, from `to_tsvector` of the question, without `IGNORED_WORDS`. In the design's test, asking for all words missed the right tour.
- Several parts of one item count once, with the best part. Equal scores are ordered by `doc_id`, so the order never jumps.
- `TourSource.allowed` reuses `visible()` and `TourBrowser._filter`; that method moves out of the class as `filtered(stmt, params)`. `TourSearch` gets `group_size` (tours with `max_group_size` at least that). Features go through `not_refused`, and `preferred` is `confirmed_count`.

- [ ] **Step 1: Write the failing tests:** a hidden tour, and one of a suspended provider, vanish while their entries still exist; a $250 tour never appears under $200; a date's own price counts with a month; unanswered features stay, "no" goes; a question of only stop words or an emoji gives an empty word list, no error; quotes, `&`, `|`, `!`, `:*` and a NUL are harmless; a tour with three parts appears once.
- [ ] **Step 2 to 4:** Run (fail), implement, run (pass). Check the query plan with 5,000 tours. Commit `Search by words and by meaning`.

### SE3.2 One ranking

**Files:** create `app/search/ranking.py`, `tests/unit/search/test_ranking.py`.

**Interfaces, produces:** `def merged(lists: Sequence[Sequence[Hit]], k: int = 60) -> list[str]`: first by `preferred`, most first, then by the sum of `1 / (k + rank)` with ranks from 1, then by id.

- [ ] Tests: first in both lists beats first in one; an item in one list only is kept; two confirmed features go above one, whatever the rank; empty lists give an empty list; the same input always gives the same order. Then implement. Commit `Merge the lists into one ranking`.

### SE3.3 Saved answers

**Files:** create `app/search/answers.py`, `tests/integration/test_search_answers.py`.

**Interfaces, produces:** `class Answers: async def get(self, sentence, today) -> Saved | None; async def save(self, sentence, today, *, reading=None, vector=None); async def used(self, sentence, today, results: int)`.

- The key is SHA-256 over the normalised sentence, both model names, `SearchConfig.version` and the current month, because "next month" means something else later.
- A sentence with an email address, or 8 digits or more in a row, is answered but never saved.
- A result of `read_by_rules` is never saved as a reading: the next visitor should get the AI's.

- [ ] Tests for each of these, plus: a changed version or month misses; two saves at once keep one row. Then implement. Commit `Keep the AI's answers for 30 days`.

### SE3.4 The whole search

**Files:** create `app/search/service.py`, `tests/integration/test_search_service.py`.

**Interfaces, produces:**

```python
@dataclass(frozen=True)
class Found:
    ids: list[str]; reading: Reading
    mode: Literal["full", "no_reading", "words_only"]
    closest_only: bool            # nothing matched well; these are the nearest
class Search:
    async def sentence(self, text: str, *, may_use_ai: bool) -> Found
    async def exact(self, words: str, filters: dict[str, Any], *, may_use_ai: bool) -> Found   # after a chip was removed
```

Order of work: saved answer, else budget, then both models **at the same time**, each with its own time limit; close every database session before that; then check the reading, make the lists, merge, count.

- Time limits: the 95th percentile of SE2.3, rounded up to half a second, and at most 3 seconds each.
- One or two words skip the reading model and use the rules. Meaning search still runs.
- Nothing left to look for ("under $50"): `allowed_only`, in the project's default order.
- `closest_only`: no hit by words, and no meaning distance under `MAX_DISTANCE`. Then the nearest 6. The number comes from the test searches with no right answer.

- [ ] **Step 1: Write the failing tests:** each row of the design's "When something goes wrong" table; both models down answers within the time limits with `words_only`; the same sentence twice makes one AI call; no session is open while the AI is asked (a fake that checks the pool); `exact` never asks the reading model; "under $50" gives all allowed tours; a visitor who leaves (cancelled request) leaves no broken budget or answer.
- [ ] **Step 2 to 4:** Run (fail), implement, run (pass). Commit `Answer a sentence, with or without AI`.

### SE3.5 The address

**Files:** create `app/modules/tour_search/{__init__,router,schemas,service}.py`, `tests/integration/test_search_api.py`; modify `app/main.py`, `app/rate_policies.py`, `app/gateway/routes.py`.

**Interfaces, produces:** `GET /api/v1/search/tours?q=…` or `?words=…&max_price=…&features=…`, not both (422). Answer `TourSearchAnswer(items: list[FoundTourOut], understood: UnderstoodOut, mode, closest_only)`. `FoundTourOut` is `TourCardOut` plus `not_confirmed: list[str]`. `UnderstoodOut` has the same fields as the list's filters, plus `words` and `ignored`.

- Limits: the existing `SEARCH` for the route, and `SMART_SEARCH = RatePolicy("smart_search", "10/minute")`. When the second is used up nothing is refused: `may_use_ai` is False. A saved answer doesn't count.
- Only `mode == "full"` may be kept by the edge. Add `no_store(request)` to `app/gateway/routes.py`, which takes the `cache_public` mark away. Otherwise a weak answer from a bad minute could be shown for up to a day.
- Cards are loaded by id in one query, again through `visible()`, and put back into the ranking's order.

- [ ] **Step 1: Write the failing tests:** the design's example finds the right tour first with saved answers; 201 characters get 422; the 11th new sentence in a minute gets 200 with `words_only`; `Cache-Control` differs by mode; no log line and no error holds the sentence; the matrix and OpenAPI files are current.
- [ ] **Step 2 to 4:** Run (fail), implement, run (pass). Commit `Add the search address`.

### SE3.6 The quality gate and finish

- [ ] `tests/integration/test_search_quality.py` loads the 60 tours, runs the 50 searches with saved answers, and compares three ways: today's list, words only, full. It fails when the full way finds a right tour in the first 5 for fewer than 80%, reads fewer than 90% correctly, is not better than words only, or shows one tour that breaks a filter.
- [ ] Not reached: adjust `MAX_DISTANCE`, `IGNORED_WORDS`, feature words or the instructions, never the expected answers. Still not reached: stop and show Ahmed.
- [ ] Full review, PR, CI, Ahmed's go, merge.
- [ ] **Ahmed's test:** open `/api/v1/search/tours?q=…` with three sentences of his own, one in Arabic.

---

# Phase SE4: the website (`feat/search-4-website`)

### SE4.1 One search box for words and sentences

**Files:** modify `src/pages/home/HeroSearch.tsx`, `src/features/tours/{search,api}.ts`, `src/features/tours/ToursPage.tsx`, `src/features/tours/components/{ActiveFilters,TourCard}.tsx`; create `src/features/tours/components/SearchNotice.tsx`; tests beside them.

- Typed text goes into the address as `ask` (at most 200 characters). Text from old links with `q` still works as today.
- The understood filters appear as chips. Removing one replaces `ask` in the address by `words` and the filters that are left, so back, reload and sharing work, and the sentence isn't read again.
- Sort shows "Best match" first. Newest, rating and price sort the found tours in the browser, without a new request. "Most booked" is not offered here.
- A card shows "Hotel pickup not confirmed" for wished-for features without an answer.
- Notices: `closest_only`: "No exact match. These are the closest tours." · `ignored` price: "Prices are in US dollars, so we didn't use the price in your search." · Nothing about missing AI: the visitor can't do anything with it.
- Placeholder: "Try: a family desert trip under $200 with hotel pickup". While loading, the old list stays dimmed and the status says "Searching".

- [ ] **Step 1: Write the failing tests:** the address goes through every step and back; removing a chip with the keyboard moves the focus as today; month and type chosen on the home page stay together with the sentence and win over it; an answer that arrives late never replaces a newer one; the notices are read by screen readers.
- [ ] **Step 2 to 4:** Run (fail), implement, run (pass). Commit `Search with a sentence`.

### SE4.2 What admins see, privacy and analytics

**Files:** create `src/features/admin/search/`, `app/modules/tour_search/report.py`; modify `app/analytics_config.py`, `docs/analytics/catalog.json`, `src/pages/PrivacyPage.tsx`, admin navigation; tests beside them.

- `GET /api/v1/admin/search/report?days=30`: searches, share without AI, share that found nothing, neurons used today of 10,000, and the 20 most frequent sentences that found nothing. Admin only, in the access matrix.
- `tours_searched` gets `by_sentence: bool = False`. Never the words.
- Privacy page: what you type is sent to Cloudflare to understand it, kept 30 days without your name or account, and please don't type personal details.

- [ ] Tests, implementation, commit `Show admins what search does not find`.

### SE4.3 Finish

- [ ] Journey: ask with a sentence, see the chips, remove one, open a tour. It runs with the saved answers.
- [ ] Full review, PR, CI, Ahmed's go, merge. Update the status and roadmap docs.
- [ ] **Ahmed's test:** three sentences on his phone, then Admin → Search.

---

## Spec coverage

| Design section | Tasks |
|---|---|
| Understanding the sentence | SE2.2, SE2.3, SE3.4 |
| Tour features | SE1.1 to SE1.4 |
| Ranking, closest tours | SE3.2, SE3.4 |
| The API | SE3.5 |
| Pieces a project supplies, three tables | SE2.4, SE2.5 |
| Keeping it in step | SE2.5 |
| When something goes wrong | SE3.4, SE3.5 |
| Free allowance | SE2.4 |
| Security and privacy | SE2.2, SE3.3, SE3.5, SE4.2 |
| How we know it is good | SE2.3, SE3.6 |
| Before SE2 can go live | SE2.0, SE2.1 |
