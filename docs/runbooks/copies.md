# A second copy of the API

Live has one copy: Railway's Free plan allows no more. This page says when a second one is worth it and how to turn it on. The proof that it works: [ADR 21](../adr/0021-two-copies.md).

## When

- The API's CPU is above 80% at busy times, and a [profile](load-tests.md) shows no waste. One copy is within the targets up to about 40 to 50 requests a second.
- Or a restart of the API must not be noticed any more.

A second copy doesn't help when the database is slow or full. It makes that worse.

## How

1. **Railway's plan** has to allow more than one replica. That needs a card.
2. **Variables**, before the second copy starts: `RATE_LIMIT_STORE=postgres`. Without it, somebody who guesses passwords gets twice the tries.
3. **Check** that `S3_BUCKET` is set. Photos on the server's own disk would be there for one copy only.
4. **Check the connections** against the table below.
5. **Railway → the API → Settings → Scale**: 2 replicas in the same region as the database.
6. **Monitoring** has to change: see below.

Back to one copy: 1 replica. The variable can stay.

## Connections to the database

| | Connections |
| --- | --- |
| Requests and background work, each copy | up to 15 |
| Counts for all copies together, each copy | up to 3 |
| One copy | 18 |
| Two copies | 36 |
| Two copies during a deploy, when two new ones run beside them | 72 |
| Three copies during a deploy | 108 |

Neon's smallest size allows [about 105](https://neon.com/docs/connect/connection-pooling.md), and the daily backup needs one or two. So a third copy doesn't fit during a deploy. It needs a smaller pool in each copy, or a larger database.

**Not Neon's pooled address** (the one with `-pooler`): the API sets its time limits when it connects, and a pooler like that can refuse it. The API then doesn't start. That would need a change in the code first.

## What stays apart

- **General limits** (300 requests a minute for each address, and the like) are counted by each copy, so two copies allow twice as many. They stop floods, and Cloudflare does that before us. The same goes for the daily limit of error reports from browsers.
- **A blocked address** is known to the other copy after a minute at most.
- **Circuit breakers and load shedding** protect one copy each. That is right: one can have a problem that the other doesn't have.
- **`/metrics` tells about one copy**, and nobody can choose which one answers. Its counters would jump between two copies and the graphs would be wrong. Before the second copy starts, the measurements have to be sent by each copy, as the traces are already.

## When a copy dies

- Requests that it was working on are lost: a visitor sees an error. A booking can be sent again without fear, because of its `Idempotency-Key`.
- The other copy goes on at once.
- Work that it had saved but not finished (an email, an event) is done by the other copy as soon as that one has something of its own to do, or by the next scheduled jobs, at most 30 minutes later.
