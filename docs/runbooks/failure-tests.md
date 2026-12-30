# Failure tests

They answer what visitors see, and what is left behind, when something that the API depends on breaks. Everything runs on one machine in Docker: [infra/failures](../../infra/failures). **There is no setting to point them at the live site.** Why it is built like this: [ADR 20](../adr/0020-failure-tests.md).

They run on each pull request that changes the API or the lab, with one copy of the API and with two, in parts side by side, about 10 minutes. By hand: GitHub → Actions → **Failure tests** → Run workflow.

On your own machine, with Docker and uv:

```
cd infra/failures
uv run --project ../../backend pytest test_payments.py
```

With two copies behind a balancer: `LAB_COPIES=2 uv run …`. Two labs at once need a name each: `LAB_PROJECT=second uv run …`.

## What is broken, and what has to happen

| File | We break | Has to happen |
| --- | --- | --- |
| `test_database.py` | The database is frozen or gone for a minute, slow, or works too slowly | An error within 15 seconds, `/ready` within 2, normal again within 30 |
| | The connection is lost while a booking is saved | The same key again gives one booking |
| | It is gone just after an email was sent | The email is sent again: once more, not more often |
| `test_payments.py` | Paymob is silent when somebody wants to pay | The booking waits, and nobody pays twice |
| | Its message comes many times, too late, or never | Applied once. Too late: the money goes back |
| | It is silent before or after a refund | It is asked before anything is sent again |
| `test_services.py` | Email is down for an hour | Bookings work, and the emails go out later |
| | The AI is slow, silent or gone | The search answers by words |
| | The photo storage is silent or gone | Only uploads fail |
| `test_killed.py` | The API is killed in a booking, an event, an email, a refund, a payment message | The work is finished once. Only an email can arrive twice |
| `test_two_copies.py` | One of two copies is killed, alone or under load | The other one goes on, and finishes what was left |
| | Both do the same at the same moment: jobs, one booking, the same error, a guessed password | It counts, and happens, as with one copy |

After every test: the places taken equal the open bookings, every booking that a visitor was told about exists once, Paymob's record equals our ledger, and no event, email or refund is left behind.

## Measured

On 30 December 2026, on one machine:

| The database is | Slowest answer | `/ready` | First booking after it is back |
| --- | --- | --- | --- |
| Frozen for a minute | 15.3 s | 2.0 s | 0.6 s |
| Gone for a minute | 0.4 s | under 0.1 s | 0.8 s |

## When a test is red

1. **An error in the teardown** means that a rule is broken after the test: something was lost or doubled. That is the worst kind. The message names the rule and the rows.
2. **"… so nothing was broken"** means that the lab didn't break what it should. The test says nothing about the API; look at the lab.
3. **A time over its limit** by a second can be a busy machine. Start it once more.

The last lines of the API's log are under each failure.

## A new outside service

1. Give it a way in `compose.yml` and `WAYS`, its name in `NAMES`, and a stand-in in `outside.py` that keeps a record.
2. Test it silent (`freeze`), gone (`cut`), and with its answer lost (`lab.lose_next`), which is the case that sends things twice.
