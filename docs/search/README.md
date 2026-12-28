# Sentence search

Visitors search with a sentence: "A family-friendly desert tour under $200 with hotel pickup". The
website asks `GET /api/v1/search/tours`, from the search box of the home page and of the tour list. Why it is built like this: [ADR 17](../adr/0017-search-core.md),
[design](../superpowers/specs/2026-12-26-semantic-search-design.md),
[plan](../superpowers/plans/2026-12-26-semantic-search-plan.md).

## The parts

| Where | What |
|---|---|
| `app/search/` | The core. Imports nothing from the app; a test checks that |
| `app/search_config.py` | The filters a sentence can hold, the two models, the daily limits |
| `app/integrations/search.py` | Tours as the core's items, and the settings |
| `search_entries` | The index: one row per model, tour and part of its text. `embedding` is null until the AI has answered |
| `search_answers` | What the AI said about a sentence, for 30 days |
| `search_usage` | Neurons and searches per day (UTC), for 400 days |

## How a tour gets in

1. An admin approves it. `TourApprovedIndexer` saves its words, in parts of at most 1,500 characters.
2. The worker's `search` step asks Workers AI for the meaning of up to 16 parts per call. It holds no
   database connection meanwhile, and saves the answer only if the text is still the same.
3. Every 30 minutes `search_compare` looks for tours that are new, changed or no longer public, whatever the
   cause, and puts the index right. Then it wakes the worker for the meaning of what changed.

When the AI doesn't answer, the step tries again after 1, 4, 16 minutes and so on, at most 6 hours. When the
budget is used up it waits for 00:00 UTC. An error here never delays an approval or an email.

## How a search goes

1. Rules read the sentence: prices, days, people, months, places, features. If that was all of it, the
   tours that fit are the answer.
2. Otherwise the AI is asked, unless its answer for the same sentence is saved: the reader for the filters
   and the words that are left, the embedder for the meaning, both at the same time. Each gets 3 seconds. In
   the comparison of the models 95 of 100 calls took at most 1.56 (reader) and 1.07 seconds (embedder), but
   on the live site 2 and 1.5 seconds were too few in 3 of 10 new sentences each. Some calls to the embedder
   get stuck, also with 3 seconds. So when it hasn't answered after 1, it is asked a second time and the
   first answer of the two counts (`app/search/again.py`). "This month" goes by the date in UTC. What the
   reader says is checked: only filters that we know, in their limits, and numbers that are in the sentence.
3. The words and the meaning each give a list of at most 50 tours, only of those that are visible now and fit
   the filters. The lists are merged. Tours that have more of the wished-for features come first; a
   provider's "no" leaves the tour out, and what they haven't answered is in `not_confirmed`.

`understood` in the answer has the filters by the names of the request. To change one, send the filters that are left
with `words` instead of `q`: then nothing is read again.

On the website the address has `ask` for a sentence. Its filters are shown as chips and in the filter panel. Whoever
changes one goes on with `words` and the filters that are left; `words=` without a value says that the
sentence was all filters. Text from old links with `q` still searches the plain list
(`frontend/src/features/tours/search.ts`).

| `mode` | Meaning |
|---|---|
| `full` | With all the help that was needed |
| `no_reading` | The reader didn't answer in time: rules read the sentence |
| `words_only` | No meaning: the AI is off, slow, out of budget, or this address asked more than 10 new sentences in a minute or 100 in a day |

`closest_only` is true when nothing matched well. Then the six nearest are shown, or without the AI six that
fit the filters. In the log, `search_ai_failed`, `search_ai_broke` and `search_budget_spent` say why the AI
didn't help. `search_asked_again` stands there for each second call to the embedder, with who answered
(`won`). No log line holds a sentence. How often it happens is in `search_usage` (`searches`, `without_ai`,
`found_nothing`).

`tests/integration/test_search_quality.py` keeps the quality: the 50 searches with the models' saved
answers. Run it with `-s` to see the numbers.

## What was not found

Admins see it under **Search**: how many searches there were, how many found nothing or went without the AI,
today's neurons, and the 20 most frequent sentences whose last search found nothing. Sentences that needed no
AI are only in the counts, because only those that the AI answered are saved.

## Turning it on

Set `SEARCH_AI=on`, `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_AI_TOKEN` ([settings](../runbooks/deploy.md#settings)).
What is still to do, and what today has used:

```sql
SELECT model, count(*) AS parts, count(*) FILTER (WHERE embedding IS NULL) AS to_do, max(attempts)
FROM search_entries GROUP BY model;
SELECT * FROM search_usage ORDER BY day DESC LIMIT 7;
```

If `to_do` stays above 0, look for `search_embedding_failed` in the log: its `reason` has the HTTP status and
Cloudflare's error number, never a text.

To build the index anew, empty `search_entries` and run `ANALYZE search_entries`. The next `search_compare` fills it.

## Changing a model

The workflow **Search quality** (`.github/workflows/search-quality.yml`, started by hand) runs the test
searches in `backend/tests/search_quality` against the models in `scripts/search_quality.py` and writes a
table and `answers.json`. Save the chosen models' answers from it in that folder: the tests use them, so that
CI needs no AI.

- **The reader:** change `READER`.
- **The embedder, also with 768 numbers:** add it to the end of `EMBEDDERS` and deploy. When `to_do` is 0 for it,
  put it first, and in a later deploy remove the old one. Its entries go by themselves.
- **Another number of dimensions** needs a migration of both `embedding` columns.
- When the texts are put together in another way (`TourSource.documents`, `app/search/texts.py`), raise
  `TEXT_VERSION`: everything is indexed again. For the minute of the deploy both versions run and undo each
  other's entries, which ends with the old one.

## Using the core in another project

Copy `app/search/` and write four things: a `Source` with your items (`app/search/ports.py`), your list of
`Filter`s, a migration with the three tables (`define_tables` adds them to your metadata), and something that
calls `Search.sentence`, `Index.mark` when an item changes, `Index.compare` now and then, and `EmbedStep.run` in the background.
