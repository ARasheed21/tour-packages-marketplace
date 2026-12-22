# Payments

Travelers pay for a booking on [Paymob](https://paymob.com)'s page after the provider accepted it. The
design is in the [spec](../superpowers/specs/2026-12-22-payments-design.md), and the decisions are in
[ADR 13](../adr/0013-payments.md).

Built in phases: PY1 (paying, **built**), PY2 (refunds), PY3 (what each provider is owed), PY4 (payouts
and receipts), PY5 (real money). Until PY5 only test mode is meant to be used.

## How it goes

```text
request ──> pending ──accept──> awaiting_payment ──paid──> accepted ──> completed / no_show
                                       └── 24 hours without a payment ──> expired
```

| Where | What it does |
| --- | --- |
| `app/contracts/payments.py` | What can be paid for (`Payable`) and what others read (`PaymentView`) |
| `app/modules/payments/service.py` | Starting a payment, and applying a result. Read its first lines about locks |
| `app/modules/payments/rates.py` | The daily exchange rate |
| `app/modules/payments/gateways/` | Paymob, and the fake one |
| `app/integrations/payments.py` | Bookings as something to pay for, their routes, and the job for unpaid ones |

Tables: `payments` (one per booking), `payment_attempts` (one per page we asked for), `payment_callbacks`
(every signed message once, without personal data) and `exchange_rates`.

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
- Not documented: how an empty value is written in the signature, how often a message is sent again, and
  whether a page can be closed early. The code depends on none of the three.
