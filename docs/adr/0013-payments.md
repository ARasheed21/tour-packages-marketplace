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
- Money that arrives for a closed booking (`paid_late`), or twice (`paid_twice`), is marked on the booking
  and emailed to our team, who return it in Paymob's dashboard until refunds are built (PY2).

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
- Refunds and voids that somebody makes in the dashboard are kept as messages, and change nothing yet.
- Emails about a paid booking say that our team returns the money.
