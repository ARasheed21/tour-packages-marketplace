# Cancellation policy design

Date: 2026-12-22 · Status: **approved by Ahmed on 2026-12-22 with all six recommendations** · Repo: main at `d0ce549`

Every tour gets one cancellation policy, created by an admin and chosen by the provider. The policy says what percentage of the price a traveler loses, depending on how long before the start they cancel. Each booking keeps its own copy, so later changes never affect it. Until payments exist, the penalty is calculated, shown and recorded, but nothing is charged.

## Decisions needed

Approving the design accepts these recommendations unless you change one.

| # | Question | Recommendation | Why |
| --- | --- | --- | --- |
| 1 | Can a provider change the policy of a published tour without a new admin approval? | Yes | Every policy on the list was already written by an admin. Today, editing a published tour means unpublishing it and waiting for approval |
| 2 | What happens to the cancellation text providers wrote themselves? | Hide it from travelers, show it to the provider while they choose, delete it in the last phase | It could contradict the real policy |
| 3 | Which rule do existing open bookings get? | A copy of the Flexible policy | It keeps today’s free period. Nothing was paid online for these bookings, so no penalty can ever be charged |
| 4 | Is there a free period after the provider accepts? | Not in the first version | A pending request is already free to cancel, and the traveler sees the penalty before booking |
| 5 | With payments: what if the deposit is smaller than the penalty? | Keep the deposit and don’t chase the rest | Collecting more needs a second charge and causes disputes |
| 6 | With payments: does the platform take commission on a kept penalty? | Yes, at the booking’s normal rate | The provider and the platform share the loss in the same way as a sale |

Questions 5 and 6 can wait until the payments design. They are here because they shape what the booking must store.

## How it works today

- A tour has an optional free-text policy. Nothing enforces it.
- The enforced rule is one platform setting, `cancellation_cutoff_hours` (24 by default). It applies to every accepted booking, including old ones when an admin changes it.
- After that limit the traveler can’t cancel at all, so the place stays blocked.
- A provider can’t cancel an accepted booking.
- The booking doesn’t store who cancelled it. Only the event and the audit log know.

## Data model

*Diagram: A tour links to a policy, and a booking keeps its own copy (data model · policy, rules, tour and booking)*

Cancellation policy · name, description · active, default\
Policy rule · hours before the start · penalty %\
Tour · link to one policy · chosen by the provider\
Booking · copy of the policy and rules · free cancellation (time moved) · who cancelled · penalty % and amount\
uses one policy\
has 1 to 5 rules\
is for one tour\
policy and rules copied when booked

**`cancellation_policies`** (new)

| Column | Type | Notes |
| --- | --- | --- |
| `name` | text, unique | For example “Moderate” |
| `description` | text | One or two sentences that travelers read |
| `is_active` | yes/no | Inactive policies can’t be chosen. Tours already using one keep it |
| `is_default` | yes/no | Exactly one, and it must be active. New tours start with it |

**`cancellation_policy_rules`** (new, one to five per policy)

| Column | Type | Notes |
| --- | --- | --- |
| `policy_id` | link to the policy |  |
| `min_hours_before` | whole number, 0 to 2160 | The rule applies from this many hours before the start. Unique within the policy |
| `penalty_percent` | whole number, 0 to 100 | Share of the booking’s total price |

The rule that applies is the one with the largest `min_hours_before` that is not more than the time left. A policy must have a rule at 0 hours, and the penalty can never get smaller as the start gets closer.

**`tours`** gains `cancellation_policy_id`, required before a tour can be sent for approval.

**`bookings`** gains:

| Column | Type | Notes |
| --- | --- | --- |
| `cancellation_terms` | JSON | The policy’s id, name, description and rules at the moment of booking |
| `free_cancellation` | yes/no | Turned on when the tour’s start time is moved after booking |
| `cancelled_by` | traveler, provider, admin or system | Filled for old cancellations where the audit log still shows it |
| `penalty_percent`, `penalty_amount` | number, money | Set on cancellation or no-show. Empty on older bookings, which means unknown, not zero |

**A policy’s rules can’t be edited after it is created.** An admin who wants different rules creates a new policy and deactivates the old one. This way an admin can never silently change the terms of a provider’s live tour. The name and description can still be corrected.

## Starting policies

| Policy | Free until | Then | Last period |
| --- | --- | --- | --- |
| Flexible (default) | 24 hours before |  | 100% |
| Moderate | 7 days before | 50% until 24 hours before | 100% |
| Strict | 14 days before | 50% until 7 days before | 100% |

Flexible takes its free period from the live platform setting when the migration runs, so if you changed the 24 hours, it follows your value.

## Who can do what

| Action | Admin | Provider | Traveler |
| --- | --- | --- | --- |
| Create a policy, correct its text, activate, set the default | Yes | No | No |
| Choose a tour’s policy | No | Own tours | No |
| See the policy | Yes | Yes | On the tour, before booking, and on the booking |

Policies are never deleted, only deactivated. A provider can change the policy while the tour is a draft, rejected, unpublished or published, but not while it waits for approval. The change applies to new bookings only.

## Cancellation rules

| Who cancels | When | Penalty |
| --- | --- | --- |
| Traveler | Request still pending | 0% |
| Traveler | Accepted, before the start | From the booking’s own copy of the policy |
| Traveler | Accepted, and the start time was moved | 0% until the new start |
| Traveler | After the start | Not allowed. They can report a problem, as today |
| Provider | Accepted, before the start, with a reason | 0% |
| Admin or system | As today | 0% |
| Nobody: marked as no-show | After the start | 100% |

- **Amount:** total price × penalty %, rounded to the cent. Time is counted from the tour’s exact start in its own time zone, as the current deadline is.
- **On the limit:** cancelling exactly 24 hours before still counts as 24 hours before, as today.
- **Places:** every cancellation frees the places at once, also a late one.
- **No-show corrected to completed:** the penalty is cleared. The opposite correction sets it to 100%.
- **Pending requests:** a provider still uses Reject for these. Cancel is only for accepted bookings.
- **Suspended providers:** they can’t cancel. An admin handles their accepted bookings, as today.

### Protection against surprises

- **Penalty changed while deciding:** the traveler may open the page just before a limit and confirm just after it. The website sends the amount it showed. If the real penalty is different, the API refuses and the page shows the new amount.
- **Policy changed while booking:** the website sends the policy it showed. If the provider changed it in the meantime, the API refuses and the traveler sees the new policy first.

### Example

A $400 booking with the Moderate policy. The tour starts on Saturday 20 February 2027 at 09:00 Cairo time. The last column assumes payments exist and the full price was paid.

| Traveler cancels | Penalty | Refund |
| --- | --- | --- |
| Until 13 Feb, 09:00 | $0 | $400 |
| After that, until 19 Feb, 09:00 | $200 | $200 |
| After that, until the start | $400 | $0 |

## Effect on payments

The booking records the penalty. The future payments service decides the money from it:

```
kept   = the smaller of (amount paid, penalty)
refund = amount paid − kept
```

| Case, for a $400 booking | Paid | Penalty | Kept | Refund |
| --- | --- | --- | --- | --- |
| Full payment, 50% penalty | $400 | $200 | $200 | $200 |
| 20% deposit, 50% penalty | $80 | $200 | $80 | $0 |
| 20% deposit, free cancellation | $80 | $0 | $0 | $80 |
| Provider cancels | $400 | $0 | $0 | $400 |

- **Split of the kept money:** the platform takes its normal commission and the provider gets the rest. At an example rate of 10%, a $200 penalty gives $20 to the platform and $180 to the provider.
- **Provider cancels:** full refund and no commission. Who pays the gateway’s fees is a question for the payments design.
- **Refund status:** it belongs to the payments service. The booking stays simply “cancelled”.
- **Legal check:** some countries may limit a 100% penalty. No lawyer has checked this, and it should be done before real money moves.

## Effect on the rest of the system

| Area | Change |
| --- | --- |
| Platform settings | `cancellation_cutoff_hours` is removed. The policy replaces it |
| Tour approval | A tour needs a policy before it can be submitted |
| Tour page and booking form | Show the policy name, its description and a small table with real dates for the chosen departure |
| Traveler’s booking page | Shows the penalty now and when it next changes. The cancel dialog shows the amount before confirming |
| Provider’s booking page | New Cancel button with a required reason, which the traveler sees |
| Admin pages | New Cancellation policies page. Bookings can be filtered by who cancelled, which shows providers who cancel often |
| Emails | Cancellation emails include the penalty. The traveler also gets one when they cancel themselves, which doesn’t happen today |
| Audit log | Records new policies, policy changes on tours, and who cancelled with which penalty |
| Analytics | The cancellation event also carries who cancelled and the penalty %. The offer history records the policy, which the pricing engine can use later |
| Public page cache | A policy change can take up to 60 seconds to show on the tour page. The check at booking covers that gap |

While there are no payments, the website says: “Penalty under this policy: $200 (50%). Nothing is charged on this website.”

## API changes

| Route | Change |
| --- | --- |
| `GET /cancellation-policies` | New. Active policies, for the provider’s list |
| `GET`, `POST /admin/cancellation-policies` and `PATCH …/{id}` | New. List, create, correct the text, activate, set the default |
| `PUT /provider/tours/{id}/cancellation-policy` | New. Choose the tour’s policy |
| `POST /provider/bookings/{id}/cancel` | New. Reason required |
| `POST /bookings` | Also accepts the policy id the traveler saw |
| `POST /bookings/{id}/cancel` | Also accepts the penalty the traveler confirmed. Leaving it out means 0, so an old browser tab can never cancel with a hidden penalty |
| Tour and booking responses | New `cancellation_terms`. Bookings also show the current penalty, when it next changes, who cancelled, and the final penalty |

New errors, all 409: `CANCELLATION_POLICY_CHANGED`, `CANCELLATION_PENALTY_CHANGED` and `CANCELLATION_POLICY_INACTIVE`. `CANCELLATION_WINDOW_CLOSED` stays and now means that the tour has started.

The old fields `cancellation_policy` (text) and `cancellation_deadline` stay until the last phase, so the website and the API can be deployed separately. The text is returned empty, and the deadline becomes the last free moment.

## Migration of existing data

1. Create the Flexible policy from the live setting and make it the default.
2. Give every existing tour the Flexible policy. Providers can choose another once phase 2 is live.
3. Copy Flexible onto every pending or accepted booking whose tour hasn’t started. Finished bookings stay as they are.
4. Fill `cancelled_by` for old cancellations from the audit log where possible.

## Build phases

Each phase is one pull request, safe to run alone, with a stop for your test.

| Phase | Contents | Your test |
| --- | --- | --- |
| CP1: policy and penalty | Tables and migration, all tours on Flexible, the copy on each booking, penalty calculation, late cancellation, free cancellation after a moved start, traveler pages and emails | Cancel one booking early and one late, and check the penalty shown and saved |
| CP2: choosing a policy | Admin policies page, Moderate and Strict, the provider’s choice, the check at booking, analytics | Create a policy, choose it for a tour, and check that an older booking keeps its terms |
| CP3: provider cancellation | Provider’s Cancel button and emails, the filter by who cancelled, removal of the old text and old fields | Cancel an accepted booking as a provider, and check the traveler’s email |

Payments should start after CP3.

**Automated tests** cover the exact limits (one second before and after), clock changes, rounding, two people cancelling at once, a policy changed during booking, and the migration in both directions.

## Not included

- Policies written by providers
- Cancelling only some travelers of a booking
- Cancelling a whole departure with one click. The provider cancels its bookings one by one for now
- An admin removing a penalty, for example for illness. This belongs with the refund and dispute workflow
- Collecting money and paying refunds, which belong to the payments service
