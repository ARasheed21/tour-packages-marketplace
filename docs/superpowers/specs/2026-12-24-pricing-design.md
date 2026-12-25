# Pricing recommendations: first version design

Status: **approved by Ahmed on 2026-12-25 with all five defaults** · The original, with the diagram, is the Claude Doc https://claude.ai/artifact/NEWHwitbCmve1GddhLs2rz

Dec 24, 2026 · @Ahmed Rasheed

Version 1 suggests a price for each upcoming tour date, using clear rules instead of AI. The provider sees the price and the reasons, then uses it or dismisses it. Nothing changes a price by itself.

The engine is a small Python package in its own repository, so other projects can use it. Everything about tours stays in the marketplace. Nothing is built yet.

## Decisions

Approved on 25 December 2026 with all five defaults.

| # | Question | Default | Other choice |
| --- | --- | --- | --- |
| 1 | May a provider change a live tour’s price without a new approval? | Yes, any amount, and every change is logged | Changes above a limit go to an admin |
| 2 | May each date have its own price? | Yes, optional. An empty one uses the tour’s price | One price per tour, so suggestions are per tour |
| 3 | Is the engine’s repository public? | Yes, like the marketplace. Installing it then needs no password | Private, which needs a token in GitHub Actions and Railway |
| 4 | May a suggestion use other providers’ prices? | Yes, public prices only, from at least 5 other providers | Only the provider’s own numbers, which is safer legally |
| 5 | How far may suggestions move a price? | 15% in 30 days | Any other number, it is one setting |

## What stays from the full design, and what waits

The main idea stays: a core that knows nothing about tours, and a pack for each kind of business. Parts that need data, or a second business, wait until there is one.

| Part of the full design | Version 1 | When the rest comes |
| --- | --- | --- |
| Core and domain packs | Yes, with 4 parts per pack instead of 14 methods | When a second project needs more |
| Recommends only, never writes a price | Yes | Stays this way |
| Limits and rounding | Yes, as Python settings | A rules language (YAML), if people who don’t code must edit rules |
| Reasons for each price | Yes | More reasons with more rules |
| Versions on each suggestion | Engine version and rules version | Model version, with the first model |
| Snapshot of the facts used | Yes, saved with the suggestion | A feature store, if a model needs one |
| Confidence as a number (0.82) | No. It says “limited” or “good” evidence | With a model whose numbers were checked |
| Trying several prices and scoring them | No. The rules give one price | With the first model |
| Model registry, shadow mode, drift checks | No | With the first model |
| Own server, generic web routes, old API adapter | No. It is a package, and there is no old API | If a project that isn’t Python needs it |
| Hotels, SaaS and shop packs | No. A small made-up shop in the tests proves the core is general | With a real project |

## First, prices must be able to change

Today a provider could hardly use a suggestion. I checked the code of 24 December (commit `3781290`):

- **A live tour’s price is locked.** The provider must take the tour offline, edit it and wait for an admin again.
- **A tour has one price for all its dates.** “Raise the price of the busy Friday” can’t be done.
- **Booking is already safe.** The price is per person and copied onto the booking. If it changed after the traveler saw it, the booking is refused with `PRICE_CHANGED`.

So the first phase is in the marketplace:

1. **A live price edit.** A new `PUT /provider/tours/{id}/price`, built like the existing change of cancellation policy: it takes the tour’s lock, so each booking gets either the old or the new price.
2. **A price per date.** An optional `price_per_person` on `tour_dates`, editable until the date starts. Existing bookings keep their price.
3. **An honest “from” price.** Tour cards, sorting and price filters use the lowest price among open future dates. The tour page shows the price of the chosen date. The “from” price is saved on the tour, updated when the provider changes a price or a date, and by the scheduled run every 30 minutes for dates that sold out or passed. A booking doesn’t update it, because travelers would then wait for each other.
4. **A log of price changes.** Who changed which price, from what to what, when, and which suggestion was used, if any. The 15% limit needs it, and so does learning later.
5. **Analytics follows.** Offer history and price checks read the date’s price. Otherwise it would record wrong prices from the first day.

A lower price has one side effect: a traveler who can still cancel for free may cancel and book again for less. The provider sees this warning before lowering a price on a date that has bookings.

## How a suggestion is made

The marketplace collects the facts about one date and hands them to the engine. The engine has no database, no network and no clock of its own, so the same facts always give the same answer.

*Diagram: The engine suggests, and only the provider changes a price (one suggestion, from facts to results)*

Coloured box: the separate engine package. All others: the marketplace.\
Facts of one date · Price, places sold, days left · Prices of similar tours\
Pricing engine · Rules, limits, rounding · Never saves anything\
Saved suggestion · Price, reasons, versions · Ends after 48 hours\
Provider decides · Use this price, or dismiss · The answer is saved\
Normal price edit · Checked again, then logged · Only when it is used\
Bookings that follow · Results per suggestion · New facts for the next one

### The engine package

Its name for now is `pricing-engine`. It has one main function:

```python
result = recommend(facts, policy, now)   # Suggestion or NoSuggestion(reason)
```

A pack gives it four things:

- **Facts:** its own data class. The engine only requires a current price and a currency.
- **Rules:** functions that read the facts and return a change in percent with a reason code, or nothing.
- **Limits and rounding:** the allowed range, what blocks a suggestion, and the price steps.
- **Messages:** one sentence for each reason code.

### The rules for tours

These numbers are my starting guesses, not measured values. They sit in one settings file. “Sold” means places in accepted bookings, so waiting requests can’t push a price up.

| Reason | When | Change |
| --- | --- | --- |
| Filling fast | 70% or more sold, 14 or more days left, at least 2 bookings | +10% |
| Filling early | 50% or more sold, 30 or more days left, at least 2 bookings | +5% |
| Many places left | Under 20% sold, 3 to 14 days left | -10% |
| Below similar tours | More than 15% under their middle price | +5% |
| Above similar tours | More than 15% over their middle price | -5% |

Only the first matching rule about places counts. It is added to the rule about similar tours.

**Similar tours** have the same destination, category and length (1 day, 2 to 3, 4 to 7, or 8 and more), compared by “from” price per day. Each other provider counts once. With fewer than 5 other providers the rule stays silent, so at first most suggestions will come from places sold.

Website views are left out, because anyone can fake them, for example to make a competitor lower its price.

### The order of steps

1. **Stop early** if the date is sold out, starts in under 3 days, had a price change in the last 7 days, or no rule applies.
2. **Add up** the changes to get a target price.
3. **Find the allowed range:** at most 15% from the price of 30 days ago, and never under the provider’s own lowest price, if they set one.
4. **Move the target into the range.** A limit may shorten a change but never turn a raise into a cut.
5. **Round inside the range:** to $1 below $50, to $5 below $200, to $10 above.
6. **Say nothing** if the result is less than 3% from the current price.

Rounding happens inside the range, so no later step can break a limit. I tried these steps on 200,000 random cases in a throwaway script, and no suggestion went past a limit.

**Example.** A date costs $120, and did 30 days ago. 15 of 20 places are sold, 21 days are left, and 7 similar providers have a middle price of $150 for the same length.

- Filling fast (+10%) and below similar tours (+5%) give a target of $138.
- The limit is also $138. Rounded to $5 inside the range, the suggestion is **$135**.
- The provider reads: “15 of 20 places are sold with 21 days left. Similar tours cost about $150.”

Evidence is called “good” when both kinds of rules point the same way, otherwise “limited”.

## What the marketplace stores and offers

A new module, `app/modules/pricing`, saves every suggestion with the provider’s answer. The file `app/pricing_config.py` holds the tour rules, and `app/integrations/pricing.py` collects the facts.

### One table for suggestions

`price_suggestions` keeps:

- the tour, the date and the provider
- the current and the suggested price, with currency
- the reasons, the evidence and the facts used
- the engine version and the rules version
- the status, when it was made, when it was answered and when it ends

The status is `open`, `used`, `dismissed` or `expired`. A suggestion lasts 48 hours. It holds no traveler data and is kept for 25 months, like the detailed analytics totals.

### Calls

| Call | What it does |
| --- | --- |
| `POST /provider/tours/{id}/price-suggestions` | Returns a suggestion, or the reason for none, for each open future date. Reuses the open ones while their facts are the same |
| `POST /provider/price-suggestions/{id}/dismiss` | Saves “no”, with an optional reason from a short list. The same direction isn’t suggested again for that date for 14 days |
| `POST /provider/price-suggestions/{id}/use` | Sets the date’s price through the same function as a normal price edit, and logs which suggestion it came from |

A price therefore changes only when the provider presses the button. Before saving, the server makes the suggestion again. If it would be different now, the answer is 409 `SUGGESTION_OUTDATED` and the provider sees the new one.

Providers reach only their own tours. They can set a lowest price per tour, which nobody else on the site sees. An admin setting turns all suggestions off.

### On the website

The provider’s dates page shows the suggested price beside the current one, with the reasons, **Use this price** and **Dismiss**. When there is none, it says why, for example “Not enough bookings yet”.

### Fair competition

Tools that recommend prices from competitors’ data are under watch. California’s law, in force since January 2026, covers tools with two or more users, bans forcing users to follow them, and [doesn’t clearly exempt public prices](https://www.clearygottlieb.com/news-and-insights/publication-listing/californias-antitrust-law-amendments-kick-in-targeting-algorithmic-pricing). [EU and UK authorities](https://www.morganlewis.com/pubs/2025/10/algorithmic-pricing-emerges-as-enforcement-priority-for-eu-and-uk-antitrust-regulators) treat shared pricing tools as a priority too. So version 1 has three fixed rules:

- It uses only prices that anyone can see on the site, never another provider’s bookings or places.
- It shows a middle price from at least 5 other providers, and never names one.
- Ignoring a suggestion has no effect on ranking, fees or anything else.

This is my reading, not legal advice. Ask a lawyer before real marketing starts. The other choice in decision 4 leaves out other providers’ prices completely.

## Build order

Four phases, each with a stop for your own test.

| Phase | Where | What you can test |
| --- | --- | --- |
| PE1 Prices can change | Marketplace | Edit a live price, give one date its own price, see “from” prices and book |
| PE2 The engine | New repository | Nothing to click. Its tests show the example above and the made-up shop |
| PE3 Suggestions | Marketplace | See, use and dismiss suggestions on the dates page |
| PE4 Results | Marketplace | An admin page: how many were used, and what happened next |

PE1 is useful even if the engine is never built.

The engine is released as a file on its GitHub releases page, and the marketplace installs one exact version from there. [uv supports this directly](https://docs.astral.sh/uv/concepts/projects/dependencies/). A new engine version changes nothing here until we update it.

### What must be tested

- **Engine:** random facts never give a price outside the limits, and the same facts give the same answer. The shop pack works without any word about tours.
- **Prices:** a booking made during a price change gets the old or the new price, never a mix. After a scheduled run, a sold-out or past date no longer sets the “from” price.
- **Suggestions:** an outdated one is refused, a provider can’t see another’s, and no answer contains another provider’s name or bookings.

## When AI comes in

AI starts when there are results to learn from, not on a date. PE4 collects them: for each answered suggestion, the bookings for that date in the 14 days before and after, and how full it was in the end.

These numbers show what happened after a suggestion, not what it caused. Prices often rise because demand is already high, so a simple model would learn that higher prices sell more. [A study of hotel prices](https://pubsonline.informs.org/doi/full/10.1287/mnsc.2021.4261) worked around this by using price recommendations and the managers’ delay in following them. That is why each suggestion and the time of its answer are saved from the first day.

A first check makes sense at about 300 answered suggestions and 500 bookings, with several prices for the same tours. That threshold is my guess. A model then joins as one more rule: the limits, the reasons and the provider’s decision stay the same.
