# Failure tests design (reliability phase 3)

Approved by Ahmed on 2026-12-29 as part of the five reliability phases. This page holds the details for building it.

**Goal.** Break each thing the API depends on, on purpose, and prove that no booking and no payment is lost or doubled. And measure how long a restore from the daily copy takes.

## The lab

The real API image, a real Postgres, and stand-ins for Paymob, the two email services, the AI and the photo storage. Between the API and each of them sits one [Toxiproxy](https://github.com/Shopify/toxiproxy), which makes the way slow, silent or gone. Never the live site: it has one copy and few visitors, so a fault there would only hurt people and prove nothing.

The stand-ins keep a record of what they received. That is what makes "nobody paid twice" checkable: our own tables can't prove what the other side did.

Toxiproxy can't cut a connection at one exact moment. Two other means do:

- **While saving:** a trigger in the lab's database holds a commit open for some seconds. Cutting or killing in that time hits the same moment in every run.
- **After the other side acted:** the stand-in does what it was asked, and then hangs up without an answer.

Waiting is shortened, not skipped: the due times in the database are moved into the past, as if the time had gone by.

## What is broken, and what has to happen

| We break | Expected |
| --- | --- |
| Database slow, frozen, or gone for a minute | A clear error within the 15-second limit, normal again within 30 seconds, nothing half saved |
| Connection lost exactly while saving a booking | The same key again gives one booking |
| Paymob silent when somebody wants to pay | The booking waits, a later try works, nobody pays twice |
| Paymob silent after a refund was sent | It is asked before anything is sent again |
| Payment message twice, late or never | Applied once |
| Email services down for an hour | Bookings work, the emails go out later |
| AI slow or gone | Search answers by words |
| API killed in a booking, an event, an email, a refund | After the restart the work is finished once |
| Photo storage down | Only uploads fail |

After each test the same rules are checked:

1. The places taken on each date equal its open bookings, and never exceed the capacity.
2. Each booking that a visitor was told about exists, exactly once.
3. What Paymob's stand-in received and returned equals our ledger.
4. No event is left behind, and each took effect once.

An email can arrive twice, if the API dies after sending it and before saving that. Email has no undo, so the choice is "maybe twice" or "maybe never".

## The timed restore

In the private backup repository: take the newest copy, restore it into an empty database, start the API on it with emails, payments and background work off, and ask it questions. The clock gives the real recovery time. Switching the running site over is practised in phase 5, on staging.

## Choices

- **Pytest, not a program of its own.** Each row is a test with a name, and it fails like every other test.
- **Real processes and real connections.** The unit tests already use fakes for these cases. What they can't show is what a driver, a pool and a killed process do.
- **On each pull request that changes the backend or the lab,** unlike the load tests: a failure test has no noise from the speed of the machine, because its limits are wide.
