# Two copies design (reliability phase 4)

Approved by Ahmed on 2026-12-29 as part of the five reliability phases. This page holds the details for building it.

**Goal.** Prove that a second copy of the API can be added by changing settings only. Live keeps one: Railway's Free plan allows no more. It matters today too, because the old and the new version can meet during a deploy.

## What one copy keeps in its memory

| State | With two copies | Decision |
| --- | --- | --- |
| Limits for sign-in, passwords, bookings, payments, emails and the AI | Doubled | In Postgres, when `RATE_LIMIT_STORE=postgres` |
| General limits (each address, each person, searches, uploads) | Doubled | Stay in memory. They stop floods, and Cloudflare does that first |
| Failed sign-ins that lead to the bot check, refusals that lead to a block | Counted apart, so an attacker gets more tries | In Postgres, with the same setting |
| Pause between two emails about the same problem | Two emails | In Postgres, always: it is asked only when something is wrong |
| Blocked addresses | The other copy learns of a change within a minute | Accept |
| Load shedding, circuit breakers | Each copy protects itself | Correct as it is |
| Wake-up of the background worker | Wakes its own copy | Correct: row locks prevent double work |
| Migrations at the start | Both apply them at once | One waits for the other |
| Photos on the server's disk | Each copy has its own | Two copies need `S3_BUCKET` |

## How the shared counts work

- **One statement for all counts of a call.** Each count happens only if the one before it had room. Without that, one address could use up the limit of somebody else's email and lock them out.
- **No transaction around it**, so it is one trip to the database and the row is locked only for that moment.
- **The database's clock** decides which window it is. Two copies' clocks differ.
- **The key is a keyed hash.** It holds an email and an address, which don't belong in a table. And a very long "email" would not fit into the index, so its count would fail.
- **Three connections of their own.** A booking already holds a connection when it is counted. If the count needed a second one of the same fifteen, fifteen bookings at once could all wait for each other.
- **If the database doesn't answer within 2 seconds**, the copy counts in its own memory. The limit is then per copy again, but never gone.
- Windows are fixed. Around the end of one, somebody can get up to twice the limit for a moment.

## Proof

Two copies behind nginx, which picks one at random as Railway does. The failure lab gets a second copy with `LAB_COPIES=2`.

| We do | Expected |
| --- | --- |
| Sign in too often, through both copies | The same limit as with one copy |
| Fail to sign in through both, until the address is blocked | Blocked once, and by both within a minute |
| The same error on both copies | One email |
| Start the jobs on both copies at the same moment | Every booking, reminder, refund and email once |
| Kill one copy while visitors book | Bookings go on, nothing is lost or doubled |
| Start both copies on an empty database | Both start |
| All failure tests of phase 3 again | The same results |
| The load tests of phase 2 again | How much more two copies serve, and what runs out next |

## Choices

- **Postgres, not Redis.** Redis is faster and the usual answer. Here it would be one more service that can fail, for a few routes that are rarely called. The report says at which load that changes.
- **No sticky sessions.** Railway has none, and with nothing in memory that matters, none are needed.
