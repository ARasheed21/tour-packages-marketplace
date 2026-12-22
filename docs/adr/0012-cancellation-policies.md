# 12. Cancellation policies: tiered rules, copied onto each booking

**Decision.** A cancellation policy is a name, a text and one to five rules: from this many hours
before the start, cancelling costs this percentage of the total. A tour points to one policy
(`tours.cancellation_policy_id`), and a booking keeps a copy of its terms from the moment it was made
(`bookings.cancellation_terms`). A traveler can cancel until the tour starts, and pays the penalty of
the present rule; cancelling a request that nobody accepted yet is free, and so is a cancellation by the
provider, our team or the system. A no-show costs 100 percent. Percentage and amount are saved on the
booking. Nothing is charged: there are no payments yet.

**Why.** One number for the whole marketplace (`cancellation_cutoff_hours`) fits neither a city walk
nor a week of diving, and the provider's own free text could promise anything without the API knowing.
Rules that the API can read give the traveler one amount before they confirm, and give payments
something to work with later. The copy is what makes a promise: a policy or a tour can change, and what
somebody agreed to can't.

**Consequences.**

- The traveler sends the amount they saw (`confirmed_penalty`). When it isn't right any more, because a
  limit passed or the provider accepted meanwhile, the API answers `409 CANCELLATION_PENALTY_CHANGED`
  with the new one and cancels nothing. An old tab that sends no amount can only cancel for free.
- Hours are elapsed hours before `starts_at`, so a change of the clocks doesn't matter. Exactly on a
  limit still counts as before it. Half a cent goes up.
- When our team moves a date's start, its open bookings can be cancelled for free until the tour starts
  (`free_cancellation`).
- What the provider wrote before was hidden from travelers in CP1, and nobody reads it since CP3.
- A provider can cancel a booking they accepted until the tour starts, with a reason that the traveler
  reads. The email links to other tours at the same destination. A waiting request is declined instead,
  and a suspended provider leaves it to our team.
- The amounts can't be changed by hand. An admin who cancels for a traveler does it without a penalty.

**Where CP1 differs from
[the plan](../superpowers/plans/2026-12-22-cancellation-policy-plan.md):**

- The penalty is in the metadata of the audit entry, next to who cancelled, and not among its changes:
  it is a fact about the cancellation, and `changes` is what the page shows as "before → after".
- A lower penalty than the confirmed one is refused as well, so the traveler always confirms the amount
  that is saved.
- The setting `cancellation_cutoff_hours` is gone from the API and the website. Its row stayed until CP3,
  because the version before read it while a deploy was under way.
- A traveler who cancels gets a receipt by email, with the penalty. It isn't in their inbox on the
  website: they were just there.

**Where CP2 differs from the plan, or says more:**

- `GET /cancellation-policies` is for providers only and is never cached: travelers read the terms on
  the tour, and a policy that an admin just switched off must not stay in the list.
- Names are unique without regard to capitals, in the database as well.
- A new default changes two policies, so the audit log has an entry for each.
- A tour that the version before policies left without one got the default in migration 0023. From then
  on the policy is among the facts a tour needs for review, so the API no longer fills it in on submit.
- The booking form keeps the policy it was sent with while it isn't known whether the request arrived.
  Sending it again has to name the same one, or the API would take it for another request.
- The website sends the policy it showed. An API that doesn't know the field yet refuses it with 422, and
  then the website sends the request without it. That is for the minutes of a deploy, and goes in CP3.
- In the offer history, `free_hours` is empty when cancelling is never free. Rows from before CP2 don't
  have the field: not known. Every open date gets one new row the first time the job runs.
- Moderate and Strict are added once. A downgrade removes them only if no tour uses them.

**Where CP3 differs from the plan, or says more:**

- `provider_cancel` is an action of its own in the table of allowed changes, because it starts from
  `accepted` only, and `cancel` also from `pending`.
- A provider can cancel 10 bookings a minute. One account can still cause at most 50 emails a day; the
  travelers of later cancellations read it in their inbox on the website.
- `BookingCancelled` gains an optional `destination` (its slug), for the link to similar tours.
- The old texts went in two deploys, because the CP2 version selected `tours.cancellation_policy` while
  CP3 started: first the code stopped using it, then migration 0024 dropped it, together with the
  unused row `cancellation_cutoff_hours`. The texts are gone for good, so they were read first:
  `SELECT id, title, cancellation_policy FROM tours WHERE cancellation_policy IS NOT NULL`.
- The website no longer sends a booking a second time without the policy, and no longer falls back to
  `cancellation_deadline`: every version of the API that can still answer knows the new fields.
