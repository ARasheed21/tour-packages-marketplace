# 13. Payments: after the provider accepts, in Egyptian pounds, on Paymob's page

**Decision.** A provider for whom an admin switched on online payments gets paid bookings. When they
accept a request, the booking becomes `awaiting_payment` and keeps its places for 24 hours, never
longer than until the start. The traveler pays on Paymob's own page, and only then the booking is
`accepted`. Without a payment it expires (`expired_reason: payment_timeout`). Prices stay in US dollars;
the amount is in Egyptian pounds at the exchange rate of the day, fixed by the first try to pay. The
commission is copied onto the booking when it is requested.

The module `app/modules/payments` knows nothing about bookings. It pays for a `Payable`
(`app/contracts/payments.py`), and `app/integrations/payments.py` makes one from a booking. Paymob is
behind a small port (`ports.py`), next to a fake gateway for tests.

**Why.** Nobody pays for a trip that the provider may decline, so most refunds never happen. An
Egyptian merchant account settles in pounds, and whether Paymob charges in dollars isn't documented.
On Paymob's page no card number ever reaches us.

**The rules that keep the money right.**

- Only Paymob's own word counts: a signed message, or its answer when we ask. What the browser brings
  back is ignored.
- A message is found by Paymob's order number, which is signed. The amount, the currency, the
  integration and the mode (test or live) have to fit, or it is kept, reported and not applied.
- One function (`service.apply`) decides what a result means, whoever brought it: the message, the
  traveler who comes back, or the scheduled job. A paid payment never goes back to unpaid.
- Locks are taken in one order: the date and the booking first, then the payment, then the attempt.
  Paymob is never called while a row is locked.
- One attempt can be open at a time, and the database checks it. A link is given again for 15 minutes.
  After that, Paymob is asked about it before a new one is made.
- Before an unpaid booking expires, Paymob is asked as well, 15 minutes after the deadline. While there
  is no clear answer the booking waits, for a day at most.
- An hour after a payment page has ended, Paymob is asked about it one last time, whatever became of
  the booking. So a payment is found, and returned when it isn't due, even if its message never came
  and the booking had closed. Without a clear answer it is asked again for 7 days, then our team gets
  an alert (`payment_attempts.last_asked_at`).
- Money that arrives for a closed booking (`paid_late`), or twice (`paid_twice`), goes back by itself,
  all of it (since PY2).

**Consequences.**

- `PAYMENTS` is `off`, `test` or `live`, for the whole platform. There is one hosted environment, so the
  switch on each provider makes it possible to try it with one of them. In test mode every page says so.
- Bookings that exist already, and those of other providers, stay as they were: money on the day.
- A booking that waits for its payment holds places and counts as an open request of the traveler. It
  isn't a booking in the tour's numbers yet, and the provider sees no contact details. Both sides can
  cancel it for free.
- The rate comes from [ExchangeRate-API](https://www.exchangerate-api.com)'s free service, once a day. One
  that moved by more than 20% waits for an admin. The last one is used for 3 days, then paying pauses.
- The callback address has no limit per visitor and ignores the block list, here and at the edge. It
  takes 64 KB at most, and nothing without a signature.

**Where PY1 differs from [the plan](../superpowers/plans/2026-12-22-payments-plan.md), or says more:**

- `POST /bookings/{id}/payment` needs no `Idempotency-Key`: asking again gives the same link by itself.
- Paymob's page can be opened once per link. So the payment page also offers a new one.
- The rate is also fetched when somebody opens the payment page and there is none, such as right after
  payments were switched on. The scheduled job may be hours away then.
- A suspended provider's unpaid bookings are cancelled by our team, and not rejected, because the
  traveler already read that they were accepted. Paid ones stay for an admin, as accepted ones did.
- How Paymob writes an empty value in what it signs isn't documented. Three ways are accepted; each
  still needs the secret. The first real test payment shows which one it is.
- Refunds and voids that somebody makes in the dashboard are kept as messages, and change nothing by
  themselves. The next refund of that payment sees them.

## Refunds (PY2)

**Decision.** What a cancellation returns is decided and saved together with the cancellation, and a
worker sends it right afterwards. The traveler gets the paid amount minus the penalty, in pounds, with
the penalty's share rounded once (`split.py`). An admin can give back more, up to what is left.

**Never twice, although Paymob has no key against it.** Before every try we ask Paymob how much of the
transaction went back. Our own finished refunds of it add up to a known total:

| Paymob says | We do |
| --- | --- |
| The same total | Send it |
| More, by exactly this refund | It is done: an answer got lost, or somebody did it in the dashboard |
| Anything else | Nothing. An admin decides |

An answer of 200 doesn't count as proof. The refund is done once the payment itself shows it. For each
transaction only the oldest open refund is handled, so two can't be mixed up.

**What goes wrong, and what happens then.** No answer: ask again after 30 minutes. A refusal: once a day,
five times in all, with an email to our team about the first. After that, or when it stays unclear for
five days, the payment **needs attention**. An admin tries it again, or says that they solved it.

**Where PY2 differs from the plan, or says more:**

- A payment stays `paid` when money goes back. How much did is read from its refunds. The version before,
  which runs beside this one during a deploy, knows no other state.
- `needs_attention` now only means that a person has to act. Late and double payments no longer do.
- An admin's refund names what they saw as left. After any other refund it is refused, so a double click
  can't send it twice.
- What our team gave back before counts when the booking is cancelled later: in all, the traveler gets
  what the policy says, or what they already have if that is more.
- The migration makes refunds for what PY1 left to be done by hand: late and double payments, and paid
  bookings that were cancelled. The worker sends them after the deploy. One that somebody has already
  refunded in full in the dashboard is recognised and not sent again.
- The traveler's payment no longer has the field `attention`. It has `refunds`, and
  `refund_if_cancelled` for the cancel window.

## Provider balance (PY3)

**Decision.** Every movement of money is a row in `ledger_transfers` with where it came from and where it
went. Rows are only added: a trigger refuses changes, as in the audit log. A balance is a sum of rows, never
a number somebody edits.

| When | From | To |
| --- | --- | --- |
| A booking is paid | `gateway` | `held` |
| It ends and money stays | `held` | `payee` (the provider), `commission` |
| A refund is sent | `held` | `gateway` |
| Our team returned it another way | `held` | `platform` |
| A refund after the end | `payee`, `commission` | `held`, and on to `gateway` once it is sent |

**One function, safe to repeat.** `update_ledger` compares a payment with its rows and adds what is missing.
Each row has a unique key for its cause, so running it twice adds nothing. A job runs it for whatever was
missed: payments from PY1 and PY2, and those the version before handles during a deploy.

**The wait.** Closing a booking makes one row in `payment_earnings` with what is kept, both shares, and the
moment it is ready. Whether it is ready is decided when somebody reads it, so a late job delays nothing.

**Checked every day.** The first run of the jobs after midnight UTC compares the ledger with the payments,
refunds and earnings, and looks for payments that still aren't settled after `catch_up`: their rows fit each
other. Either sends an email and names the payments.

**Bank accounts** are encrypted with a key that is only in the environment, together with the provider's id:
a row that is copied to another provider can't be opened. The first key encrypts and all of them read, so a
key can be replaced.

**Where PY3 differs from the plan, or says more:**

- The migration posts nothing. The job above does it a few minutes after the deploy, with the same code as
  everything else.
- An admin's refund lowers the provider's share when it is decided, not when it arrives. Otherwise it could be
  paid out in between.
- A payment that came late or twice is nobody's earning. A second payment isn't in the ledger at all.
- If a refund that was marked as returned another way is sent once more through Paymob, both count as given
  back, and the difference comes from `platform`.
- The first bank account also pauses payouts for 3 days, like every later one. The same account again changes
  nothing.
- A refund after a payout is part of PY4, below.

## Payouts and receipts (PY4)

**Decision.** An admin makes the transfer in the bank and records it as a payout. A payout has lines, one for
each booking, and becomes a numbered receipt that both sides read. Everything on it is a copy from that
moment. A receipt is never edited, only cancelled.

```text
draft ──issue──> issued ──> confirmed
  │                │  ↑────────────↑
  │                ↓  │            │
  │             problem ───────────┘   (the provider can still confirm)
  └──cancel──> cancelled <── issued, problem
```

**What is owed is always calculated:** the share of an earning, minus its lines in payouts that were sent. A
refund after a payout makes that negative, and the next payout has a line for the difference. Cancelling a
payout makes it owed again, also when a later one corrected it already. The plan had extra "negative earnings"
for this. They would have been a second record of the same thing.

**Nothing is paid twice.** Preparing takes a lock on the provider, an earning can't be in two drafts, and the
number of its line is unique in the database. Making the receipt locks the payments in it and compares every
line again. If a refund, a problem report or a new bank account came in between, it is refused.

**The bank can be ahead of us.** When the money was sent before the change, the admin says so
(`already_sent`). The receipt then says what was really sent, and the next payout corrects the difference.

**Numbers** (`PO-2027-0001`) come from a counter row that is locked until the receipt is saved, so none is
missing or used twice. A draft has none. Test payouts count for themselves (`TEST-PO-…`).

**Where PY4 differs from the plan, or says more:**

- A draft that is out of date can be brought up to date. The plan only had cancel and prepare again.
- What was overpaid is part of every payout, and an admin can't leave it out. A payout is always above zero.
- Test payouts need no bank account and don't wait 3 days for a new one, because no money moves. Live ones do.
- Whether Paymob has sent us the money is only a hint on the draft. The field it comes from (`is_settled`) isn't
  documented, and the bank statement is what counts.
- An answer to a problem brings the receipt back to "sent", so the provider can still confirm it or
  report again.
- "PDF" is the browser's own **Save as PDF** of the page, which prints the receipt alone. No PDF library.
- The receipt shows the end of a booking's id as its number, and never who booked.
