# Payments

Travelers pay for a booking on [Paymob](https://paymob.com)'s page after the provider accepted it. The
design is in the [spec](../superpowers/specs/2026-12-22-payments-design.md), and the decisions are in
[ADR 13](../adr/0013-payments.md).

Built in phases: PY1 (paying, **built**), PY2 (refunds, **built**), PY3 (what each provider is owed, **built**), PY4 (payouts
and receipts, **built**), PY5 (real money). Until PY5 only test mode is meant to be used.

## How it goes

```text
request ──> pending ──accept──> awaiting_payment ──paid──> accepted ──> completed / no_show
                                       └── 24 hours without a payment ──> expired
```

| Where | What it does |
| --- | --- |
| `app/contracts/payments.py` | What can be paid for (`Payable`) and what others read (`PaymentView`) |
| `app/modules/payments/service.py` | Starting a payment, and applying a result. Read its first lines about locks |
| `app/modules/payments/split.py` | How a paid amount is divided: what goes back, the provider's share, the commission |
| `app/modules/payments/refunds.py` | Deciding on refunds, and what admins can do with them |
| `app/modules/payments/refund_step.py` | Sending them, once |
| `app/modules/payments/ledger.py` | Whose money it is: every movement is a row. Closing a booking, and the daily check |
| `app/modules/payments/balance.py` | What a provider has earned, and what of it is ready |
| `app/modules/payments/payouts.py` | Payouts and their receipts, from the draft to the provider's answer |
| `app/modules/payments/vault.py`, `payout_details.py` | Bank accounts: encrypted, changed, looked at |
| `app/modules/payments/rates.py` | The daily exchange rate |
| `app/modules/payments/gateways/` | Paymob, and the fake one |
| `app/integrations/payments.py` | Bookings as something to pay for, their routes, and the job for unpaid ones |
| `app/integrations/payouts.py` | The routes of payouts, and who may open the bank's confirmation |

Tables: `payments` (one per booking), `payment_attempts` (one per page we asked for), `payment_refunds`, `payment_callbacks`
(every signed message once, without personal data), `exchange_rates`, `ledger_transfers` (never changed),
`payment_earnings` (one per closed booking) `payout_details` (encrypted),
`payouts`, `payout_lines` (the copies on a receipt) and `payout_counters` (the last number of each year).

## Refunds

| Cause | What goes back | Who starts it |
| --- | --- | --- |
| The traveler cancels | What was paid, minus the penalty of the booking's policy | By itself |
| The provider, an admin or the platform cancels | Everything | By itself |
| A payment came after the booking had closed, or twice | All of that payment | By itself |
| Our team wants to give more | Any amount up to what is left | Admin → **Payments** → the booking → **Refund** |

They are sent within seconds, to the card or wallet that paid. The traveler reads on the booking how far
each one is, and gets an email when it starts and when it is sent. How it is kept from being sent twice is
in [ADR 13](../adr/0013-payments.md#refunds-py2), and what to do when one fails is in
[the runbook](../runbooks/incidents.md#a-payment-needs-a-person).

**To test it** (test mode): pay for two bookings. Cancel one while that is free, and one when the policy
takes a penalty. Compare both with the transaction in Paymob's dashboard. Then refund a part of a third.

## What a provider earns

When a paid booking ends (completed, no-show, or cancelled with a penalty), what stays is divided: the
commission of the booking is ours, the rest is the provider's. Their share then waits
`payout_wait_days` (14, under Admin → **Settings**), because Paymob needs that time to send us the money.

| On the page **Earnings** | It means |
| --- | --- |
| Upcoming | Paid, and the booking isn't over |
| Waiting | Over, inside the wait. Each booking shows its date |
| On hold | The traveler reported a problem that nobody has decided yet, or the provider is suspended |
| Ready for payout | The wait is over |
| Paid out | In payouts with a receipt that counts |

- The date is fixed when the booking ends. Another number of days is only for bookings that end later.
- A refund from our team after the end lowers the share and our commission.
- With real payments the wait is never under 14 days.
- Test and real money are never added together.
- Admins see the same numbers on the provider's page.

**Bank accounts** need the variable `PAYOUT_DETAILS_KEY` ([how](../runbooks/deploy.md)). Without it everything else works,
and providers read that an account can't be saved right now. The provider only ever sees the last four
characters again. A change needs their password. Then they get an email, and nothing is paid out for 3
days. An admin can open the whole account, with real money only after those 3 days, and every look is in
the audit log.

**To test it** (test mode): under Admin → **Settings** set the days before a payout to 0. Pay for two
bookings on a date that starts soon, and once it has started, complete one and mark the other as a no-show:
both are ready. Set it back to 14 and end a third: it waits, with its date.

## Paying a provider

1. Admin → **Payouts** lists who can be paid, and how much. Open one and choose the bookings. **Prepare payout**
   reserves them, and nobody else can pay them meanwhile.
2. The draft shows the bank account. Make the transfer in your bank.
3. Enter its day and the bank's reference, add the bank's confirmation if you like (a PDF or a picture), and
   make the receipt. The provider gets an email.
4. The provider opens it under **Payouts** and says that the money arrived, or that something is wrong. A problem
   sends you an email and is under **Needs attention**. Answer it, or cancel the receipt.

| What happens | What the site does |
| --- | --- |
| A refund after the payout | The balance goes down, below zero if needed, and the next payout has a correction |
| A refund or a report while it is a draft | The draft says so. Bring it up to date, or say that the money was sent already |
| The transfer came back | Cancel the receipt with a reason. It stays readable, and its bookings are ready again |
| No answer for 7 days | One reminder by email. It doesn't hold up the next payout |
| A draft is older than 7 days | It is under **Needs attention** |

A payout has at most 200 bookings; the rest can go into the next one. Both sides print the receipt or save it
as a PDF from its page.

**To test it** (test mode, no bank account needed): have two bookings ready, as above. Pay both in one payout with any
reference. Open and print the receipt as the admin and as the provider, and confirm it as the provider. Then
do it with another booking, cancel that receipt, and see the booking under **Ready to pay** again.

## Try it without Paymob

In `backend/.env`:

```text
PAYMENTS=test
PAYMENTS_GATEWAY=fake
```

Then switch on **Online payments** on a provider's page in the admin area. The payment page is one of
ours with four links: pay, pay but lose the message, decline, and leave. A hosted API refuses to start
with this setting.

## Switch on Paymob's test mode

1. In [Paymob's dashboard](https://accept.paymob.com/portal2/en/login), stay in **Test mode**. Under
   **Settings → API Keys** are the API key, the secret key, the public key and the HMAC secret. Under
   **Settings → Payment Integrations** are the numbers of the card and the wallet integration (the test
   ones). In older dashboards both are under **Developers**.
2. In Railway → Variables, set these six. Never send them in a chat or put them in a file here.

   | Variable | Value |
   | --- | --- |
   | `PAYMENTS` | `test` |
   | `PAYMOB_SECRET_KEY` | Starts with `egy_sk_test_` |
   | `PAYMOB_PUBLIC_KEY` | Starts with `egy_pk_test_` |
   | `PAYMOB_API_KEY` | The long one |
   | `PAYMOB_HMAC_SECRET` | |
   | `PAYMOB_INTEGRATION_IDS` | The numbers, with a comma between them |

   If one is missing or belongs to the other mode, the deploy fails, says which in its log, and the
   version before keeps running.
3. On the website: Admin → **Providers** → the provider → **Online payments**.
4. Request a tour of that provider, accept it as the provider, and pay as the traveler.

Paymob needs no address from us: each payment page is made with the address for its messages.

Test cards and wallets, from Paymob's own published examples:

| What | Values |
| --- | --- |
| Card | Mastercard `5123 4567 8901 2346`, any name such as Test Account, `01/39`, CVV `123` |
| Wallet | `01010101010`, MPIN `123456`, OTP `123456` |

To switch it off again, set `PAYMENTS=off`. Bookings that wait for a payment then expire at their
deadline. A payment that was under way is asked about once payments are back.

## What we know about Paymob, and what we don't

From [PaymobAccept](https://github.com/PaymobAccept) on GitHub, read on 2026-12-22:

- A page is made with `POST /v1/intention/` and opened at `/unifiedcheckout/`. Its secret works once.
- Messages are signed with HMAC-SHA512 over 20 fields in a fixed order. Our own reference and the amount
  refunded are **not** among them, so neither is believed.
- Asking about an order needs a token made from the API key.
- A refund is `POST /api/acceptance/void_refund/refund` with the transaction's number and an amount. It has
  no key against sending it twice. `refunded_amount_cents` of the transaction says how much went back.
- Not documented: how an empty value is written in the signature, how often a message is sent again, and
  whether a page can be closed early. The code depends on none of the three.
