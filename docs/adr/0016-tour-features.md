# 16. Tour features: a list in the code, and three answers per tour

**Decision.** A provider says about each tour what is true of it: hotel pickup, family-friendly, pets
allowed and so on, 15 in four groups. The list is code (`app/tour_features.py`), the answers are rows
(`tour_features`). An answer is yes, no, or missing. Travelers see and filter by yes only. The provider
changes answers on a live tour without a new approval.

**Why.** "With hotel pickup" has to be a real filter, not a guess from the description, and the sentence
search that comes next needs the same facts. A missing answer isn't a no: a tour whose provider hasn't
been asked yet shouldn't be shut out as if it had refused. A list in the code can be translated into words
for the search, reviewed, and tested, and nobody can type a feature that means the same as another.

**Consequences.**

- A new feature is one entry in `app/tour_features.py` and its key in the website's
  `features/tours/features.ts`, which the type check asks for. There is no migration. Names, order and groups
  come from `GET /tour-features`.
- Only `app/modules/tours/features.py` reads and writes answers. `confirmed` is for filters, `not_refused`
  and `confirmed_count` are for the sentence search.
- A "no" is never public. The provider and admins see it.
- Saving takes the tour's lock, and the audit log says which answers changed.
- The page can show an old answer for about a minute, because the edge keeps public answers that long.

**Where this differs from [the plan](../superpowers/plans/2026-12-26-semantic-search-plan.md), or says more:**

- Saving replaces the answers this version knows. One it doesn't know is left alone: a newer version may
  run beside it during a deploy.
- The website sends all answers, also those its own list doesn't know, and copes with an answer from an
  older API that has no features at all.
- Leaving with unsaved answers asks first, and a draft can't be sent for review until they are saved.
- Changing features doesn't touch the tour's `updated_at`.
