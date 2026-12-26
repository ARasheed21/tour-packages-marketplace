# 17. The search core: words and meaning in Postgres, with an AI it can do without

**Decision.** Search by sentence is a core of its own, `backend/app/search/`, that knows texts, filters and
numbers but no tours. `app/integrations/search.py` and `app/search_config.py` connect it to the
marketplace. The index is a table in our Postgres: each published tour's words (`tsvector`) and its meaning
(768 numbers, pgvector's `halfvec`). Cloudflare Workers AI turns a sentence into filters
(`gemma-4-26b-a4b-it`) and texts into numbers (`embeddinggemma-2`), within its free 10,000 neurons a day.

**Why.** A second store would have to be hosted, paid for, backed up and kept in step. In Postgres one
query can compare meaning and check that the tour is visible and affordable now. The two models were
measured on 50 searches over 60 invented tours: the reader got every filter right in 49, where the runner-up
of the other three got 31, and a right tour came first in 44 of the 45 that have one. The core apart
from the marketplace lets another project use it.

**Consequences.**

- The index holds only what is searched: title, both descriptions, what is included, place and category.
  Price, dates, status and features stay in their own tables and are read at the moment of the search.
- A tour is found by its words as soon as its approval is handled, in the transaction of the event and
  without the AI. Its meaning follows from the worker. If the AI is down or the day's budget is used up it
  follows later, by itself.
- Whatever else changes a tour (a renamed place, a suspended provider, a script) is found by a
  comparison every 30 minutes. The database compares fingerprints, so texts are read only when they changed.
- The budget is counted by us before every call, with an estimate that is rather too high. Searches stop at
  9,000 so that new tours still get in. If Cloudflare says that nothing is left, that counts.
- There is no vector index. Comparing all entries is exact, and took about 24 ms for 5,000 on a test machine.
  Look at it again at 20,000.
- The database needs the extension `vector`, 0.7 or later. So do the images in CI and in the daily backup's
  test restore.
- Backups leave out the contents of the index, which can be rebuilt, and of the saved answers, which hold
  what visitors typed.

**Where this differs from [the plan](../superpowers/plans/2026-12-26-semantic-search-plan.md), or says more:**

- 768 numbers per text, not 1,024: that is the model that won.
- Numbers and months that the reading model leaves out are taken from the sentence by rules.
- A text that the AI refused is asked again alone, so that it can't hold back the others of its call.
- `Source` has only what the index needs. `allowed`, `resolve` and `preferred` come with the search itself
  (phase SE3). There `resolve` has to accept close spellings: the model writes "Marrakesh", we have
  "Marrakech".
