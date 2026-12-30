# 21. Two copies: share only what must not double, and in Postgres

**Decision.** A second copy of the API is turned on with settings. Limits that protect passwords, emails, bookings and money are counted in Postgres for all copies together (`RATE_LIMIT_STORE=postgres`). General limits stay in each copy's memory. A lab runs two copies behind nginx, which picks one at random as Railway does, and repeats all failure tests with them: [infra/failures](../../infra/failures). Live keeps one copy.

**Why.** Everything that matters was already in the database, with row locks. But some state had stayed in memory, and nobody had tried what a second copy does to it. The lab showed it: somebody who guesses a password got 10 tries a minute instead of 5. During a deploy the old and the new version can run side by side, so this isn't only about growth.

| In one copy's memory | Two copies would | Now |
| --- | --- | --- |
| Limits for sign-in, passwords, bookings, payments, emails and the AI | Allow twice as much | Shared |
| Failed sign-ins and refusals, which lead to a bot check or a block | Notice an attacker later | Shared |
| The pause between two emails about the same problem | Send two | Shared |
| General limits | Allow twice as much | Each copy, on purpose |
| Wake-up of the background worker | Wake only its own | Each copy: `SKIP LOCKED` lets each worker take what no other one has |
| Migrations at the start | Apply them twice, and one copy fails to start | One after the other, with a lock |

**How a shared count works.**

- **One statement counts several limits in their order, and stops at the first that is refused.** If all were counted always, one address could use up the limit of somebody else's email and lock them out.
- **Its own three connections.** A request often holds one of the fifteen when it is counted. If the count took a second one from the same pool, enough requests at once would each hold one and wait for another: a deadlock that no single request shows.
- **The database's clock** says which minute it is.
- **The key is a keyed hash**, so that no emails and addresses lie in the table. It is also always short: a very long "email" would not fit into the index, its count would fail, and a failed count was no limit.
- **If the database doesn't answer in 2 seconds, the copy counts in its memory.** Before, a failed count let everybody through.

**What we measured.**

| | One copy | Two copies |
| --- | --- | --- |
| Good answers a second, at most | 59 | 86 |
| Rate within our targets | 40 | 50: no clear difference, the runs overlap |
| 95% of pages within, at 20 requests a second | 240 ms | 138 ms |
| Tries to guess a password, in a minute | 5 | 5, or 10 if each counts for itself |
| Connections to the database that the settings allow | 15, or 18 with shared counts | 36 |

- **45% more, and not twice as much.** The API's CPU was the limit with one copy, and again with two: 98% in each, with 29 of 30 connections in use. But each of the two did less than one alone, 43 good answers against 59. We didn't measure why. Everything shared one machine with 4 CPUs, and live that would be different. [The whole report](../load-tests/2026-12-30-copies.md).
- **One copy killed under load:** in 48 repeats, somebody got a booking at least every 0.9 seconds. Of about 510 tries, 3 to 9 got none, and each worked when it was sent again with the same key.
- **The jobs on both copies at once:** each expired booking, refund and email was done by one of them.

**What the lab found.** With a very slow database some answers took 31 seconds instead of 15. Once a minute each copy reads the list of blocked addresses again. That read came before the request's time limit began, and everybody waited for it. It had always been so, but two copies read twice as often. Now a request waits one second at most, and the last list stays meanwhile. In one run before this fix, bookings also stopped for 18 seconds after a copy was killed. This fault can do that, but we didn't prove that it was the cause. The 48 repeats after the fix never showed it.

**Rejected.**

- **Redis.** It is the usual answer and counts faster. But it is one more service that can fail, needs a plan of its own, and would do here what a few statements do. A sign-in's two counts cost the database 0.47 ms of CPU and the visitor one trip. So **about 100 sign-ins or bookings a second** would take a fifth of Neon's smallest size, a quarter of a CPU. That is when Redis becomes worth a thought, or a larger database. Calls that count visits use a shared limit too, and add to it. One copy can count about 150 a second over its three connections.
- **All limits in Postgres.** Every page would pay for a count that Cloudflare makes unnecessary. It cost 26% of the requests a second when we measured it.
- **Sliding windows.** They are exact, but need more writes. With fixed ones somebody can get up to twice the limit for a moment around the end of a minute. For five tries that changes nothing.
- **Sticky sessions** (a visitor always gets the same copy). Railway doesn't have them, they spread the load worse, and an attacker simply doesn't take part.
- **A message between the copies** when an address is blocked. A minute later is early enough.

**Consequences.**

- New state in memory needs an answer to "what if there are two?". A new limit that protects money, emails or a password gets `shared=True`.
- Failed sign-ins and refusals are now counted in windows that begin with the first one, also with one copy. Before, the window moved along. For a bot check after three failures that is close enough.
- `/metrics` answers for one copy. With two, the measurements have to be sent instead.
- Each copy may use 18 connections. [The runbook](../runbooks/copies.md) adds them up.
