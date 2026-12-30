# 19. Load tests in a lab, and a tour that is read with few queries

**Decision.** k6 loads the real API image, with the live limits of 1 CPU and 0.5 GB, on a GitHub machine and never on the live site: [infra/load](../../infra/load). What the public pages show of a tour comes with joins and only the columns they need, instead of one query for each table around it.

**Why.** We had promised speed without knowing up to which load it holds. The first tests showed that the API's one CPU ran out first, while the database had more than half of its own left. A profile showed where it went: most of it into SQLAlchemy, which built and read nine queries for one list of tours. Each costs about 3 ms of the CPU and a trip to the database.

| | Before | After |
| --- | --- | --- |
| Queries for the tour list, the tour page, its dates | 9, 9, 9 | 4, 5, 2 |
| CPU for one tour list | 31 ms | 18 ms |
| 95% of the pages within, at 20 requests a second | 336 ms | 167 ms |
| Most good answers a second | 54 | 69 |
| Within the targets up to, in three runs | 25, 40, 30 a second | 50, 40, 50 a second |

The whole report with its graph: [docs/load-tests](../load-tests/2026-12-30-full.md). The CPU for one list was measured on another machine than the rest.

**How sure we are.** The time and the number of good answers changed by far more than the 10% that we count as noise. For the limit the report says "no clear difference", because our rule wants every new run above every old one, and one of each ended at 40. The first goal, 50 requests a second, held in two runs of three. It is where the limit is now, not a load to plan with. 10,000 visits a day would be about 12 requests a second at the busiest time.

**What we saw besides.**

- Above the limit the API refuses at once with a 503 and keeps giving as many good answers as before. It doesn't collapse, because it takes no more than 64 requests at a time.
- Of 200 people who wanted the last 10 places at the same moment, 10 got one and 190 were told that it is sold out. Half of them had their answer after 5 seconds, the last one after 7.
- In 30 minutes of steady load the memory stayed between 133 and 136 MB.

**Rejected.**

- **GraphQL.** It saves trips between the browser and the API. These trips were between the API and the database, where GraphQL often needs more of them. The edge can also no longer keep an answer for 60 seconds, when every question goes to one address as a POST.
- **A cache inside the API.** The edge has one already. A second one hides slow code until it is empty, and shows old prices.
- **More connections to the database.** They fill up because each request holds one for too long, not because there are too few. With a full CPU, more of them would only wait in another place.
- **Joining the photos as well.** A tour has many, so every column of the tour would come once for each photo.
- **A second copy of the API.** The Free plan allows one, and two copies would do the same needless work.

**Consequences.**

- Reading a column that a card doesn't show is an error, not a hidden query (`raiseload`). A test counts the queries of each public page.
- A new relation on a card has to be added in `tours/browse.py`: joined if a tour has one of it, by itself if it has many.
- Every Monday a short run checks 20 requests a second. A branch named `load/...` gets the full comparison.
- The lab's database is a container with 1 CPU and an even delay of 8 ms. Neon wakes up, scales and shares its machines, so live times differ. The lab compares versions; it doesn't predict the live site.
