# Payments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (or superpowers:subagent-driven-development) to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** Ahmed approved the design on 2026-12-22 with two changes, included here: a 14-day wait before every payout, and receipts for payouts between the platform and the provider. Nothing is built yet.

**Goal:** Travelers pay for an accepted booking on Paymob's page, refunds follow the cancellation policy, and every provider has a balance that becomes ready 14 days after a booking closes. An admin pays it out, and each payout has a receipt that both sides see.

**Architecture:** A reusable module `app/modules/payments` (imports only `app.core`, `app.contracts`, `app.gateway`) owns payments, attempts, refunds, the ledger and payouts. Paymob is one adapter behind a protocol. `app/integrations/payments.py` connects it to bookings. A booking change and what it means for money are saved in the same transaction; calls to Paymob happen afterwards, in a worker step, never while a row is locked.

**Tech stack:** as before. **No new dependency** (`httpx` through `ResilientClient`, `cryptography` through `pyjwt[crypto]`).

**Spec:** Claude Doc "Payments design with Paymob", https://claude.ai/artifact/21rPuXLiFjV23o5TJbCdy5, copied to `docs/superpowers/specs/` in PY1. Based on main `e852c12`.

## Global constraints

- All earlier Global Constraints still apply (layers, error envelope, UTC storage, no typed text in the audit log, additive event contract, generated files up to date).
- Lock order: provider → tour → date → booking → payment. A callback finds its payment without a lock, then takes the locks in this order and reads everything again.
- Money from Paymob is an integer in piastres, with its currency. Prices stay `Decimal` dollars. No floats.
- `PAYMENTS=off|test|live`, default `off`. Every payment stores its mode, and the ledger, balances and payouts never mix modes.
- `bookings.payment_required` is decided when the booking is made: payments are on, the provider's switch is on, and the total is above 0. It never changes afterwards.
- Keys, client secrets, bank details and full callbacks never reach a log line.
- Two versions run side by side at each deploy: new columns are nullable or have a default, new response fields are optional. The old version can't read an `awaiting_payment` booking, so no provider's switch may be on until the deploy has finished.
- One PR per phase, CI green, merge after Ahmed's go, then **stop for Ahmed to test**.

## Review focus

1. **A payment that succeeds after the booking left `awaiting_payment`** (PY1.5, PY2.3).
2. **A refund whose answer was lost** (PY2.2): asking Paymob first, never sending twice.
3. **What the signature doesn't cover** (PY1.3): `merchant_order_id` and `refunded_amount_cents` are unsigned.
4. **Every place that lists `pending` and `accepted`** (PY1.4) must decide what `awaiting_payment` means there.
5. **Callback and expiry job at the same moment** (PY1.5): both take the booking's lock, and one wins.

6. **A booking paid out twice** (PY4.1): two admins at once, a cancelled receipt, a correction after a payout.

## Phase PY1: pay for a booking (`feat/payments-py1-pay`, migration 0025)

### PY1.1 Contract, tables, boundary

- [ ] `app/contracts/payments.py`: `Money(amount_minor, currency)`, `Payable(reference_type, reference_id, payer_id, payee_id, price, description, due_at, commission_percent)`, `PaymentState`.
- [ ] `modules/payments/models.py`: `payments` (unique `reference_type, reference_id`), `payment_attempts` (unique `gateway, mode, gateway_order_id`; unique `gateway, mode, gateway_transaction_id`; at most one open attempt per payment through a partial unique index), `payment_callbacks` (unique `gateway, signature`), `exchange_rates` (unique `base, quote, day`).
- [ ] `bookings`: status `awaiting_payment`, `payment_required` (default false), `payment_due_at`, `commission_percent`, reason `payment_timeout`. Provider profile: `online_payments` (default false).
- [ ] Settings `commission_percent` (10), `payment_window_hours` (24).
- [ ] Boundary tests like the media and analytics ones. Migration tested in both directions. The enum value is added outside the transaction that uses it.

### PY1.2 Exchange rate

- [ ] `rates.py`: daily job reads `https://open.er-api.com/v6/latest/USD` through `ResilientClient("rates")`, checks that the rate is above 0 and within 20% of the last one, and saves it. A larger jump alerts and is not used until an admin confirms it.
- [ ] A rate older than 3 days: `409 PAYMENT_UNAVAILABLE` and an alert.
- [ ] Conversion is pure and tested: price × rate, half up to the piastre. Saved at the first attempt and kept for the booking's other attempts.
- [ ] Credit link on the payment page.

### PY1.3 Gateway protocol and Paymob adapter

```python
class PaymentGateway(Protocol):
    async def create_checkout(self, attempt: CheckoutRequest) -> Checkout: ...      # order id, url
    def read_callback(self, body: bytes, query: Mapping[str, str]) -> Callback: ... # raises BadSignature
    async def find_by_order(self, order_id: str) -> GatewayTransaction | None: ...
    async def get_transaction(self, transaction_id: str) -> GatewayTransaction: ...
    async def refund(self, transaction_id: str, amount_minor: int) -> GatewayTransaction: ...
```

- [ ] `gateways/paymob.py`, base `https://accept.paymob.com`:
  - create: `POST /v1/intention/`, header `Authorization: Token <secret key>`, `special_reference` = attempt id (must be unique), `expiration` = seconds to the deadline, `notification_url` on the website's address (the API's own address is locked by `ORIGIN_LOCK`), `redirection_url` = the booking's payment page. Not retried after a timeout: the attempt is closed and a new one made.
  - page: `/unifiedcheckout/?publicKey=…&clientSecret=…`
  - look up: `POST /api/auth/tokens` with the API key (valid 60 minutes), then `POST /api/ecommerce/orders/transaction_inquiry` or `GET /api/acceptance/transactions/{id}`.
- [ ] Signature: HMAC-SHA512 over the 20 documented fields in the documented order, booleans as `true`/`false`, constant-time comparison. How an empty value is written is undocumented: capture a real one in test mode and fix it in a test.
- [ ] A signed message counts only if order number, amount, currency, integration ID and mode match the attempt. A mismatch is stored and alerted, never applied.
- [ ] `gateways/fake.py` for tests and local work: a small page with Pay, Decline and Leave.
- [ ] Refuse to start when `PAYMENTS` is on and a key is missing, or when hosted and the keys don't match the mode.

### PY1.4 The new booking status

- [ ] `states.py`: `accept` leads to `awaiting_payment` when `payment_required`; `confirm_payment` awaiting → accepted; `payment_timeout` awaiting → expired; `cancel` and `provider_cancel` also from awaiting. `awaiting_payment` holds places and doesn't count as a booking.
- [ ] `payment_due_at = min(now + payment_window_hours, starts_at)`.
- [ ] Go through every use of `pending`/`accepted`, one decision each: `penalty._is_free` and `cancellation_now` (free), `free_cancellation_on` (include), `pending_of_traveler` for the request limit and suspension (include), provider suspension (system cancels), `CONTACT_STATUSES` (exclude), `tours/repository.py:154` and `bookings/events.py:186` when a start moves (include, and `payment_due_at` never later than the new start), reminders (exclude), analytics (new event), admin and provider dashboards.
- [ ] `BookingAccepted` is published when the booking is confirmed. New event `BookingAwaitingPayment`. `BookingExpired` gains the reason.

### PY1.5 Paying

- [ ] `POST /bookings/{id}/payment` (idempotent, own rate limit): returns the open attempt's link, or makes one. Takes a phone number when the booking has none.
- [ ] `POST /payments/callbacks/paymob`: check the signature, save and apply in one transaction, answer 200. A bad signature answers 401 and counts in a metric. It is outside the normal per-address limits, the automatic block list and the edge's general limit, with a body limit of 64 KB.
- [ ] `POST /bookings/{id}/payment/check`: asks Paymob, 10 a minute.
- [ ] Applying a result is one function for callback, check and job. A paid attempt never goes back to unpaid.
- [ ] Paid too late or twice: saved as paid and marked `needs_attention`. PY2 turns this into an automatic refund.
- [ ] Job `payment_timeouts`: asks Paymob about an open attempt before it expires the booking, and waits 15 minutes past the deadline. If Paymob doesn't answer, the booking is left for the next run, for up to 24 hours.

### PY1.6 Website, emails, docs

- [ ] Traveler: Pay button and deadline on the booking, payment page with both amounts, return page that waits for the result, a clear "Test mode" banner.
- [ ] Provider and admin labels, the provider's switch for admins, the commission and window in Settings.
- [ ] Emails: pay now, payment received, not paid in time (both sides). "Nothing is charged on this website" stays only for bookings that aren't paid online.
- [ ] Privacy page names Paymob. ADR 0013, threat model, runbook, `docs/payments/README.md`, generated files.
- [ ] Journey with the fake gateway: request, accept, pay, confirmed.

**Ahmed sets:** a Paymob account with test keys; in Railway `PAYMENTS=test`, `PAYMOB_SECRET_KEY`, `PAYMOB_PUBLIC_KEY`, `PAYMOB_API_KEY`, `PAYMOB_HMAC_SECRET`, `PAYMOB_INTEGRATION_IDS`.

**Ahmed's test:** switch on online payments for his own provider, book, accept, pay with a test card, see it confirmed. Let a second booking expire.

## Phase PY2: refunds (`feat/payments-py2-refunds`, migration 0026)

### PY2.1 What is owed back

- [ ] `payment_refunds` (one open refund per payment through a partial unique index) and a pure `split(paid, price, penalty, commission)`: kept, refund, platform, provider. Property tests: the parts always add up to what was paid, and none is below 0.
- [ ] `apply_action` calls the port `settle(session, booking)` before it returns, so the cancellation and the refund are saved together.
- [ ] Correction between no-show and completed: no refund either way.

### PY2.2 Sending a refund

- [ ] Worker step `RefundStep`: mark `sending` with the refunded total that Paymob reports now, commit, call `POST /api/acceptance/void_refund/refund`, then read the transaction again.
- [ ] After a lost answer: read the total. Unchanged → send again. Higher by exactly this amount → done. Anything else → `needs_attention`.
- [ ] A clear refusal (for example too little balance): once a day for 5 days, then `needs_attention` and an alert.
- [ ] Tests with a fake Paymob that times out before and after it did the work.

### PY2.3 The rest

- [ ] Late and double payments become automatic full refunds.
- [ ] `GET /admin/payments` with filters, `POST /admin/payments/{id}/refunds` with amount and reason, audited, limited to what is left.
- [ ] Traveler sees the refund's status on the booking. Emails: refund started, refund sent.
- [ ] Cancel dialog shows the refund next to the penalty.

**Ahmed's test:** cancel one paid booking for free and one with a penalty, compare both with Paymob's dashboard, then an extra admin refund.

## Phase PY3: provider balance (`feat/payments-py3-balance`, migration 0027)

- [ ] `ledger_transfers`: debit account, credit account, amount, currency, mode, reason, reference, unique key per cause. Insert only, enforced by a trigger as in the audit log.
- [ ] Postings: paid (`gateway → held`), refund (`held → gateway`), booking closed with money kept (`held → provider`, `held → commission`), payout (`provider → paid_out`, PY4), refund after closing (reversed first). Payments from PY1 and PY2 are posted once by the migration.
- [ ] **The 14-day wait:** `provider_earnings`, one row per closed booking: kept, commission, share, `closed_at`, `ready_at = closed_at + payout_wait_days`. `closed_at` is `completed_at` for completed and no-show, `cancelled_at` for a kept penalty. A correction between completed and no-show keeps the first `closed_at` and changes no amount.
- [ ] Setting `payout_wait_days`, default 14, at most 60. With `PAYMENTS=live` a value below 14 is refused, and an earning from a live payment always waits at least 14 days. `ready_at` is stored, so a later change applies only to bookings that close afterwards.
- [ ] Ready = `ready_at` has passed, no open problem report, no dispute (the flag comes in PY5), provider not suspended, not in a payout. Calculated when read, so a late scheduled job can't delay it.
- [ ] A refund after closing lowers an earning that isn't in a payout yet, else it adds a negative earning that is ready at once.
- [ ] `payout_details`: account holder, bank, IBAN, encrypted with `PAYOUT_DETAILS_KEY`; the provider sees the last 4 characters; an admin's look is audited. A change emails the provider and blocks payouts for 3 days.
- [ ] Provider page Earnings: upcoming, waiting with the ready date per booking, ready, paid out.
- [ ] Daily check that held money equals the open paid bookings; a difference alerts.
- [ ] Tests: one second before and after `ready_at`, all three ways to close, a report opened on day 13, the live minimum.

**Ahmed's test:** set the wait to 0 days in test mode, complete one paid booking and mark one as a no-show, and see both become ready. Set it back to 14 and see a third one wait with its date.

## Phase PY4: payouts and receipts (`feat/payments-py4-receipts`, migration 0028)

### PY4.1 Preparing and issuing

- [ ] From PY3: a refund after a payout adds a negative earning (`ledger._adjust` lowers the share today, which is only right before a payout). `check_ledger`, `balance_of` and the state `ready` have to know about payouts. Nothing is paid out while `payout_details` is missing or paused (`payout_details.paused_until`).

- [ ] `payouts`: provider, mode, currency, status (`draft`, `issued`, `confirmed`, `problem`, `cancelled`), total, number, transfer date, bank reference, business names and last 4 characters as they were, who prepared, issued and cancelled it, the provider's answer.
- [ ] `payout_lines`: payout, earning, and the amounts and tour title copied at that moment. A partial unique index lets an earning be in only one payout that isn't cancelled.
- [ ] `GET /admin/payouts/ready`, `POST /admin/payouts` (all ready earnings of a provider, or a chosen list), under the provider's lock. Negative earnings are always included. A total of 0 or less is refused.
- [ ] `POST /admin/payouts/{id}/issue`: transfer date (not in the future), bank reference, optional file. Checks every line again: a new report, dispute or refund since the draft answers `409 PAYOUT_CHANGED` with the new total. Posts the ledger rows in the same transaction.
- [ ] Numbers `PO-2027-0001`, without gaps, from a counter row locked while issuing. Test payouts are numbered `TEST-PO-…` and marked on every page.
- [ ] `POST /admin/payouts/{id}/cancel` with a reason: a draft simply frees its lines; an issued one also posts the opposite ledger rows. A cancelled receipt keeps its number and stays readable. A confirmed one can't be cancelled.
- [ ] A draft older than 7 days is listed under Needs attention.
- [ ] Bank confirmation through the media service: new private purposes `payout_proof` (PDF) and `payout_proof_image`, readable by admins and that provider only.
- [ ] A warning when Paymob's `is_settled` is not true for a payment in the draft. Only a warning: what the field promises is undocumented.

### PY4.2 The receipt

- [ ] `GET /admin/payouts/{id}` and `GET /provider/payouts/{id}`: the same receipt from the saved copies, never recalculated. No traveler names. Another provider's receipt answers 404.
- [ ] One receipt page for both sides with a print layout; "Save as PDF" is the browser's print. No PDF library.
- [ ] `POST /provider/payouts/{id}/confirm` and `/report-problem` with a note. A problem alerts the admins, who answer by cancelling the receipt or marking it as solved with a note.
- [ ] Emails: receipt issued (with a link, not the bank details), receipt cancelled, one reminder after 7 days without an answer. All steps are in the audit log.
- [ ] Pages: admin Payouts (ready, drafts, issued), provider Payouts.

### PY4.3 Tests

- [ ] Two admins prepare the same bookings at once; a refund between draft and issue; cancel and pay again; numbers without gaps under load; the total equals the lines and the ledger; access of another provider.
- [ ] Journey: ready, prepare, issue, open as the provider, confirm.

**Ahmed's test:** pay two bookings in one payout, open and print the receipt from both sides, confirm it as the provider. Issue a second one and cancel it, and see its bookings ready again.

## Phase PY5: go live (`feat/payments-py5-live`, migration 0029)

- [ ] Before it: Paymob's answers and approval, that they transfer within 14 days, legal and tax advice (also whether the commission needs an invoice next to the receipt), and an outside scheduler for `/internal/tick` (GitHub runs it 4 to 11 hours apart).
- [ ] Daily comparison of the last 3 days with Paymob: paid, refunded, missing on either side.
- [ ] Dispute flag: freezes the provider's share, released or taken back by an admin.
- [ ] An online-payment switch can only be turned on for a provider with payout details.
- [ ] Terms and refund pages, linked from the payment page. Runbook: keys changed, Paymob down, refund stuck, wrong payout.
- [ ] `PAYMENTS=live` with live keys, for Ahmed's own provider first.

**Ahmed's test:** one small real payment with his own card, its refund, then the comparison report. Other providers after that.
