# Payments design with Paymob

Status: **approved by Ahmed on 2026-12-22 with two changes (14-day payout wait, payout receipts), both included here** · Repo: main at `e852c12` · The commented original, with the diagram, is the Claude Doc https://claude.ai/artifact/21rPuXLiFjV23o5TJbCdy5

Dec 22, 2026 · @Ahmed Rasheed

Travelers pay on Paymob’s page after the provider accepts, refunds follow the cancellation policy, and each provider has a balance that you pay out by hand, with a receipt for both sides. Everything starts in Paymob’s test mode. Nothing gets built until this design is approved.

## Decisions needed

Approving the design accepts these recommendations unless you change one.

| # | Question | Recommendation | Why |
| --- | --- | --- | --- |
| 1 | When does the traveler pay? | After the provider accepts, within 24 hours and always before the start | Paying with the request would mean a refund for every request that is declined or not answered. This matches the booking design you approved on 20 December |
| 2 | Which currency is charged? | Egyptian pounds. Tours stay priced in dollars, and the traveler sees both amounts before paying | Paymob’s public pages don’t confirm dollar payments for Egyptian merchants. If Paymob gives you a dollar account, it is a settings change |
| 3 | Full price or deposit? | Full price first. Deposits can follow later | A deposit leaves the rest to be collected at the tour, which the system can’t see |
| 4 | What is your commission? | Start at 10%, one rate for everyone, changeable in the settings | The number is yours to choose. Each booking keeps the rate it was made with |
| 5 | Who pays Paymob’s fees? | The platform, out of its commission | Simple for providers. The cost is a fee you may not get back when a booking is refunded |
| 6 | How do providers get their money? | You transfer it from your bank and record it in the admin pages, which creates a receipt for both sides. Automatic payouts later | Paymob’s payouts are a separate product with its own contract and approval |
| 7 | When is a provider’s money ready? | 14 days after the booking closes, whether it was completed, a no-show, or cancelled with a penalty | Decided by you on 22 December: Paymob needs this time to send you the money. The traveler paid before the booking closed, so Paymob always has at least 14 days |
| 8 | Which payment methods? | Cards and Egyptian mobile wallets | Both can be refunded. Cash at a kiosk can’t |

## What Paymob offers

The parts this design needs exist and can be tested without real money. Currency, fees and payouts depend on your contract, so they are questions for Paymob.

| Topic | What Paymob’s own material says | Effect here |
| --- | --- | --- |
| Test mode | Test keys and test cards use the same addresses as live. Test keys are [often available before verification is finished](https://github.com/PaymobAccept/Paymob-AI-Integration-Skill/blob/main/skills/paymob-integration/SKILL.md) | You can start with only a Paymob account |
| Going live | [Nine steps](https://developers.paymob.com/paymob-docs/getting-started/integration-checklist), including papers, a contract, a risk review and a technical review | Start the paperwork early. It doesn’t depend on the code |
| Papers | Commercial registration or ID, and a bank account | Ask which ones apply to a marketplace |
| Currency | It [must match the currency of your payment integration](https://developers.paymob.com/paymob-docs/developers/intention-apis/create-intention). Dollars in Egypt are neither confirmed nor ruled out | Charge in pounds. The design keeps the price currency and the charged currency apart |
| Refunds | Full or partial, for cards and wallets. A refund can [fail when your Paymob balance is too low](https://developers.paymob.com/paymob-docs/need-help/faqs) | Failed refunds are tried again and shown to you |
| Split between sellers | Exists, but Paymob must switch it on, every seller needs a sub-account, and the request format isn’t published | Not used. It also pays sellers before the tour has happened |
| Payouts | To [wallets and bank accounts](https://developers.paymob.com/paymob-docs/beyond-payments/payouts), after a separate agreement and approval | Later |

**Fees are not published in a page I could open.** Two competitors ([XPay](https://xpay.app/blog/payment-processor-fees-egypt) and [Dodo](https://dodopayments.com/blogs/paymob-alternatives)) report 2.75% + EGP 3 per card payment. XPay adds 1 to 2% for foreign cards. Use your own contract’s numbers.

## How a booking gets paid

*Diagram: Money moves only after the provider accepts (from request to payout · dashed boxes are the exits)*

Traveler sends a request · Places are held. Nothing is charged\
Provider accepts · The traveler gets an email with a link to pay\
Within 24 hours, always before the start\
Booking is confirmed · The provider now sees the contact details\
Booking completes · By itself 3 days after the tour ends\
14 days after the booking closes, minus commission\
You transfer it and issue a receipt · The provider confirms that it arrived\
Declined or not answered · The request closes. Nothing to refund\
Not paid in time · The booking expires, places are free again\
Someone cancels\
Traveler reports a problem · The money waits until you decide

There is one new booking status, **awaiting payment**, between pending and accepted. “Refunded” is not a booking status: a cancelled booking stays cancelled, and its payment shows the refund.

Bookings made before payments are switched on keep today’s flow and are never charged. Payments are also switched on per provider, so you can test on the live site with your own provider account while everyone else works as before.

## Amounts and currency

The dollar price is turned into pounds once, when the traveler opens the payment. From then on every amount for that booking is in pounds: the refund, your commission and the provider’s share. So a change in the exchange rate can’t leave you owing more than you collected.

- **Rate:** fetched once a day from [ExchangeRate-API](https://www.exchangerate-api.com/docs/free), which is free, needs no account and allows commercial use with a small credit link. If the newest rate is older than 3 days, payment pauses and you get an alert.
- **Fixed for the traveler:** the page shows “$400.00, charged as EGP 20,000.00” before they pay. The rate is saved with the payment.
- **Foreign cards:** the traveler’s bank converts from pounds at its own rate. The page says so.

When a booking is cancelled or marked as a no-show:

```
kept     = amount paid × (smaller of price paid and penalty) ÷ price paid
refund   = amount paid − kept
platform = kept × commission rate
provider = kept − platform
```

Example: a $400 booking, a made-up rate of EGP 50, a 10% commission, and the reported card fee of 2.75% + EGP 3 (EGP 553).

| What happens | Refund, EGP | Provider, EGP | Commission, EGP | Left for you after the fee, EGP |
| --- | --- | --- | --- | --- |
| Tour completed | 0 | 18,000 | 2,000 | 1,447 |
| Traveler cancels, 50% penalty | 10,000 | 9,000 | 1,000 | 447 |
| Traveler cancels for free | 20,000 | 0 | 0 | −553 |
| Provider cancels | 20,000 | 0 | 0 | −553 |
| No-show | 0 | 18,000 | 2,000 | 1,447 |

The last column assumes that Paymob keeps its fee on a refund, which is a question for them. If providers cancel often, charging them that fee is the first rule to add.

## Rules

| Situation | What happens |
| --- | --- |
| Traveler or provider cancels before payment | Free. The booking is cancelled and the payment link stops working |
| Payment fails | The traveler can try again until the deadline |
| Deadline passes | The booking expires with the reason “not paid in time”. Both sides get an email |
| Payment arrives after the booking expired or was cancelled | Refunded in full automatically. The booking doesn’t come back, because the places may be gone |
| The same booking is paid twice | The second payment is refunded in full automatically |
| Traveler cancels after payment | Refund minus the penalty they confirmed, to the same card or wallet |
| Provider, admin or system cancels | Full refund |
| No-show | Nothing is refunded. If you correct it to completed, the money is split in the same way |
| Refund fails | Tried again once a day for 5 days, then listed under “Needs attention” |
| You want to refund more than the policy says | An admin can refund any amount up to what is left, with a reason |
| Refund after the provider was already paid | Their balance goes below zero and the next payout is smaller |
| Provider is suspended | Unpaid bookings are cancelled. Paid ones wait for you, as today, and their balance is frozen |
| Traveler disputes the charge with their bank | You mark the payment as disputed, which freezes the provider’s share. Paymob has no public way to report disputes automatically |

**Balance:** a provider sees four numbers: upcoming (tours not finished), waiting (closed, inside the 14 days, with the date each booking becomes ready), ready, and paid out.

**Earlier decisions stay as they are:** a penalty is never collected beyond what was paid, and your normal commission applies to a kept penalty.

## Payouts and receipts

Every payout has one numbered receipt that you and the provider both see. It lists each booking it pays for, so nobody has to work out what a bank transfer was for.

1. **Ready:** 14 days after a booking closes, it appears under “Ready to pay”, grouped by provider. A booking with an open problem report or a dispute stays out until you decide.
2. **Prepare:** you choose a provider. All their ready bookings are selected, and you can take some out. The selected ones are reserved, so they can’t be paid twice.
3. **Transfer:** you see the total and the provider’s bank account, and send the money from your bank.
4. **Issue:** you enter the transfer’s date and bank reference and can attach the bank’s confirmation (PDF or picture). The system creates the receipt and emails the provider.
5. **Confirm:** the provider presses “I received it” or “Something is wrong” with a note, which appears under Needs attention.

| On the receipt | Example |
| --- | --- |
| Number, issue date, status | PO-2027-0001, 8 March 2027, confirmed |
| From and to | Your business name, the provider’s business name and the last 4 characters of their account |
| One line per booking | Booking number, tour, date, outcome, amount kept, commission, provider’s share |
| Corrections | A refund made after an earlier payout, as a negative line |
| Total and transfer | EGP 27,000.00, transfer date, bank reference |

- **Download:** both sides can open the receipt at any time and print it or save it as a PDF.
- **No traveler names:** the receipt shows booking numbers only.
- **Never edited:** a wrong receipt is cancelled with a reason and stays visible, and its bookings become ready again. A new receipt gets a new number.
- **No answer from the provider:** they get one reminder after 7 days. The receipt then stays “not confirmed” and doesn’t block the next payout.
- **The 14 days are a setting.** It can be shorter in test mode, so you don’t have to wait two weeks to try it. With real payments it can’t go below 14.
- **Late money from Paymob:** if Paymob’s record doesn’t show a payment as settled yet, you see a warning before you transfer.

This is a receipt for the transfer, not a tax invoice for your commission. Ask your accountant whether you need both.

| Table or route | For |
| --- | --- |
| `payout_lines` | The bookings and corrections in each payout, with the amounts as they were |
| `GET /admin/payouts/ready` | Ready bookings per provider |
| `POST /admin/payouts`, `POST …/{id}/issue`, `POST …/{id}/cancel` | Prepare, issue the receipt, cancel |
| `GET /provider/payouts/{id}` and `GET /admin/payouts/{id}` | The receipt |
| `POST /provider/payouts/{id}/confirm` and `…/report-problem` | The provider’s answer |

## Structure

Payments become a module of their own, `app/modules/payments`, which another project can copy like the media and analytics modules. It knows “something to pay for, who pays, who is owed” and nothing about tours. Paymob sits behind one small adapter, so another provider can be added without touching the rest. No new library is needed.

| Table | Holds |
| --- | --- |
| `payments` | One per booking: price, rate, amount in pounds, commission rate, test or live, status (unpaid, paid, partly refunded, refunded) |
| `payment_attempts` | Each try on Paymob’s page: Paymob’s order and transaction numbers, result, when it stops working |
| `payment_refunds` | Amount, reason, who asked, status (due, sending, done, failed, needs attention) |
| `payment_callbacks` | Which messages from Paymob were already handled |
| `ledger_transfers` | Every movement of money from one account to another. Rows are only ever added |
| `payouts` | Each payout and its receipt: number, status, total, transfer date, bank reference, the provider’s answer |
| `payout_details` | The provider’s bank account, encrypted. Opening it is written to the audit log |
| `exchange_rates` | The daily rates |

`bookings` gains the status `awaiting_payment`, `payment_due_at`, the reason `payment_timeout`, and whether the booking must be paid online. The provider profile gains the switch for online payments.

Each ledger row takes an amount from one account and adds the same amount to another, so money can’t appear or vanish by mistake. A provider’s balance is always the sum of their rows, never a number someone edits.

| Route | For |
| --- | --- |
| `POST /bookings/{id}/payment` | Start or continue a payment. Returns the link to Paymob’s page |
| `GET /bookings/{id}/payment` | Status, amounts and refunds |
| `POST /bookings/{id}/payment/check` | Ask Paymob now, used when the traveler comes back |
| `POST /payments/callbacks/paymob` | Messages from Paymob |
| `GET /provider/balance`, `/provider/payouts` | The provider’s money |
| `PUT /provider/payout-details` | Bank account |
| `GET /admin/payments`, `POST /admin/payments/{id}/refunds` | List, needs attention, extra refund |
| `GET`, `POST /admin/payouts` | All payouts, prepare a new one |

The texts that say “Nothing is charged on this website” change for bookings that are paid online and stay for the others. Paymob requires a phone number, so the payment page asks for one when the booking has none. The privacy page must name Paymob, which receives the traveler’s name, email and phone.

## Safety

Card numbers never touch this website: the traveler types them on Paymob’s page.

| Risk | Protection |
| --- | --- |
| Someone fakes a “paid” message | Every message must carry Paymob’s signature ([HMAC-SHA512 over 20 fields](https://developers.paymob.com/paymob-docs/developers/webhook-callbacks-and-hmac/hmac/hmac-transaction-callback)). The amount, currency, order number and account must also match what was asked |
| A field outside the signature is changed | Your own reference and the refunded total are not signed. The booking is found by Paymob’s signed order number, and refunds are confirmed by asking Paymob |
| The traveler returns from Paymob with “success” in the address | Ignored. Only a signed message or Paymob’s own answer counts |
| A message never arrives, for example because the free server was asleep | The page asks Paymob when the traveler returns. The scheduled job also asks before it expires a booking |
| The same message arrives twice | Handled once, recognized by its signature. A later message about the same payment, such as a refund, has another one |
| Two browser tabs | One open attempt per booking. Both tabs get the same link |
| A refund request gets no answer | Never sent again blindly. The system first asks Paymob how much was already refunded |
| A crash between cancelling and refunding | The refund is saved together with the cancellation, and sent afterwards |
| Test payments mixed with real ones | Each payment is marked test or live, and test ones never enter a balance you pay out |

Paymob’s documents don’t say how often it repeats an undelivered message, so the design doesn’t rely on repeats.

## Build phases

Each phase is one pull request with a stop for your test. The first four run in test mode, so no real money can move.

| Phase | Contents | Your test |
| --- | --- | --- |
| PY1: pay for a booking | Payment module, Paymob adapter, awaiting payment, exchange rate, payment page, signed messages, expiry, emails | Book as a traveler, accept as your own provider, pay with a Paymob test card. Let a second booking expire |
| PY2: refunds | Automatic refunds from the policy, late and double payments, admin refunds, Needs attention | Pay and cancel for free, then with a penalty, and compare the amounts in Paymob’s dashboard |
| PY3: provider balance | Ledger, commission, the 14-day wait, balance page, bank details | Complete a paid booking and mark another as a no-show. Check that both wait, then become ready |
| PY4: payouts and receipts | Ready to pay, prepare and issue, receipt page and PDF, bank confirmation, the provider’s answer | Pay two bookings in one payout, open the receipt from both sides, confirm it as the provider. Cancel another one |
| PY5: go live | Daily comparison with Paymob, dispute freeze, live keys, texts and runbook | One small real payment with your own card, then its refund |

PY1 needs your Paymob test keys. PY5 needs Paymob’s approval of your account and a more reliable scheduler: GitHub now runs the jobs 4 to 11 hours apart, which would keep unpaid places blocked too long.

## Before real money

**Ask Paymob**

1. Do you accept a marketplace that collects money for other businesses and pays them later? Which papers do you need from me?
2. Can my account charge in US dollars, and in which currency do you pay me?
3. What are the fees for Egyptian cards, foreign cards and wallets? Do you keep the fee on a refund?
4. How many days after a payment do you transfer the money to me, is it always within 14 days, and can I keep enough in the balance for refunds?
5. For how long after a payment can I refund it? Do you repeat a message my server missed?

**Ask a lawyer and an accountant**

- Egypt’s banking law [forbids payment services without a license](https://eg.andersen.com/wp-content/uploads/2025/07/banking-law-no-194-of-2020.pdf) (Article 184). Holding providers’ money until after the tour may or may not count, and I can’t judge that.
- The same law says [transactions inside Egypt are made in pounds](https://www.mezzatlawfirm.com/en/foreign-currency-crime-egypt), with exceptions (Article 212). This supports charging in pounds. Ask whether showing prices in dollars is fine.
- Whether a 100% penalty is allowed, how to invoice your commission, and whether selling tours online needs a tourism license.

## Not included

- Deposits, installments, saved cards, Apple Pay and cash at a kiosk
- Automatic payouts through Paymob
- Tax invoices. Travelers get a payment receipt by email, and providers a payout receipt
- Different commission rates per provider
- Charging in more than one currency at the same time

## Sources

Checked on 22 December 2026. Besides the pages linked above: Paymob’s [integration guide for developers](https://github.com/PaymobAccept/Paymob-AI-Integration-Skill) (methods, refunds, split, papers) and its [API examples](https://github.com/PaymobAccept/API-Postman-Collections) (refund, status and payout requests). Paymob’s pricing, FAQ and terms pages didn’t open, so nothing here relies on them.
