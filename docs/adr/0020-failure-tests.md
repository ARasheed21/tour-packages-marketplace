# 20. Failure tests: break each dependency on purpose, and check the other side's record

**Decision.** A lab runs the real API image and a real Postgres, with a stand-in for Paymob, the email services, the AI and the photo storage: [infra/failures](../../infra/failures). [Toxiproxy](https://github.com/Shopify/toxiproxy) sits on the way to each of them and makes it slow, silent or gone. Each pull request that changes the API breaks them all, and after each test the same rules must hold: no booking and no payment is lost or doubled.

**Why.** The code had been written for these cases, and its tests used fakes for them. A fake does what its author expects. What a driver, a pool of connections and a killed process really do was never seen. The lab found four things that no fake had shown:

| We broke | Before | Now |
| --- | --- | --- |
| The database freezes | An answer after 17.0 seconds, with a limit of 15 | 15.3 seconds |
| The database is gone | `500 INTERNAL_ERROR`, as for a bug | `503 DB_UNAVAILABLE` with `Retry-After`, and an email to the team that says so |
| The photo storage is gone | `500 INTERNAL_ERROR` | `502 UPSTREAM_UNAVAILABLE` |
| The photo storage is silent | Each upload held one of the 15 database connections, and one of the threads that everybody shares, while it waited | It holds neither |

The 2 extra seconds came from the driver. When a request's time is up, SQLAlchemy closes its connection politely and waits up to 2 seconds for the goodbye, which a frozen database never sends. Now it waits 0.3 seconds.

**What held from the start.**

- A connection that is lost exactly while a booking is saved: the visitor can't know whether it worked, so the website sends the same `Idempotency-Key` again and gets the one booking.
- Paymob does a refund and its answer is lost: before anything is sent again, it is asked how much went back. Paymob has no key that would make a second refund harmless.
- Paymob's message comes five times at once, too late, or never.
- The API is killed in a booking, an event, a refund or a payment message: the work is finished once. An event is saved in the same transaction as the booking (the outbox), and is marked done in the same transaction as its effect.

**One thing can happen twice: an email.** If the API dies, or the database breaks, after sending one and before saving that, it is sent again. An email service can't be asked, and there is no undo, so the choice is between "maybe twice" and "maybe never".

**How it is made certain.** Toxiproxy can't cut a connection at one exact moment, and a test that hits it by luck proves nothing. So a trigger in the lab's database holds a commit open for some seconds, and the stand-in for Paymob does what it was asked and then hangs up. Each test also proves that the fault was there: no booking works while the database is broken, and the record of the stand-in shows no call while Paymob is silent.

**Rejected.**

- **Breaking the live site** (chaos engineering as Netflix does it). It needs many copies and many visitors, so that a fault hurts few and the numbers still say something. We have one copy.
- **Trusting our own tables.** They can't show that Paymob returned money twice. The stand-in keeps its own record, and the two are compared after every test.
- **A shorter limit for everything** instead of a shorter goodbye. A slow but working database would then fail as well.
- **Trying again inside the API when the database is gone.** Every request would wait longer and hold more, just when there is the least to spare. The visitor's own second try is safe, because of the key.
- **Waiting for the real times**, such as 30 minutes before a refund is asked about. The lab moves the due times in the database instead.

**Consequences.**

- `DB_UNAVAILABLE` can now come from every route, not only from `/ready`.
- New code that calls an outside service needs a row in the lab: what happens when it is silent, and when its answer is lost.
- While an outside service is asked, no database connection may be held.
- If the connection is lost exactly while saving, nobody wakes the background work. The scheduled jobs find it, up to 30 minutes later.
- The stand-ins behave as we understand the real services. Only a test on Paymob's test mode shows whether we understand them right.
