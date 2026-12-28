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
- `Source.allowed` returns the order of preference together with the ids, so there is no separate
  `preferred`: one statement checks both. `Source.resolver` reads the names of places and categories once
  and then answers from memory, with close spellings: the model writes "Marrakesh", we have "Marrakech".

**The search itself (phase SE3), decided while building it:**

- Two lists, by words and by meaning, are merged by rank (reciprocal rank fusion, 60). Both are joined to the
  live tours in the same statement, so the AI and the index can order tours and never decide what is shown.
- A tour that is farther from the sentence than `MIN_CLOSENESS` is left out, not shown at the end. If nothing
  is near enough and no word matches, the six nearest are shown and `closest_only` says so. The number comes from the 50
  test searches and is a compromise: of the five without a right answer, one is recognised as such.
- The AI is not asked when the rules have understood the whole sentence ("under $100 in Hurghada"), and at
  most two words are not sent to the reader.
- The limit of 10 AI searches per minute and 100 per day, for one address, counts only searches that need a new answer. Above it
  the search goes on without the AI.
- Filters may be sent beside `q` and win over what the sentence says. The website needs that for its filter
  panel. Only `q` with `words` is refused.
- An answer that is not `full` is never kept by the edge, or one bad minute would be shown for a day.
- Each list is filled with the preferred tours first and then ordered by how well they match. Otherwise a tour
  that confirmed the wished-for features could be cut off by 50 others that haven't answered.
- Saved answers carry a fingerprint of the prompt and the models, so a change needs no cleaning up. A
  sentence with an email address or a phone number is not saved, and the edge doesn't keep its answer.
- Measured with 5,040 invented tours on a test machine: about 47 ms per search without the AI's time, and
  the two lists 5 to 33 ms each. No further index is needed.
- The embedder is asked a second time when it hasn't answered after 1 second. On the live site (28 December
  2026) it missed 1.5 seconds in 3 of 10 new sentences, and with 3 seconds it missed those in 5 of 10. Asked
  alone it missed 2 of 24 and mostly took less than one. So waiting longer didn't help. A second call costs
  about 0.01 neurons. The reader answered in time and costs 9, so it is asked once.

**The website (phase SE4), decided while building it:**

- There is one search box, and what is typed there always goes to the sentence search, also a single word. The plain list
  stays for browsing with filters and for old links.
- What was chosen before a sentence was typed stays and wins over it. After a chip was removed, all filters come
  from that sentence, so the next sentence starts without them.
- When a chosen end of a range and the sentence's other end leave nothing between them ("from $300" and "under
  $200"), the sentence's goes. Features are wishes, so chosen ones are added to those of the sentence.
- A sentence is noted as not found only when no other filters were chosen beside it. Otherwise "desert" would
  look like something that is missing when only the month has no dates.
- Cloudflare's own log line per request is off, because it holds the whole address and so the sentence.
- The browser sorts what was found: at most 50 tours, which it has already. "Most booked" is missing there,
  because the cards don't have that number.
- The visitor isn't told when the AI didn't help. They can't do anything about it, and admins see how often it happens.
- The analytics event says that a sentence was used (`by_sentence`) and which place, category and price were
  understood, never the words. Only the closest tours count as nothing found.
