# Semantic search service design

Status: **approved by Ahmed on 2026-12-26 with all six defaults** · The original, with the five diagrams, is the Claude Doc https://claude.ai/artifact/SgotZq4piyM4s6ygTMg3kz

Dec 26, 2026 · @Ahmed Rasheed

## Summary

Visitors will search with a sentence, such as “A family-friendly desert tour under $200 with hotel pickup”, and get ranked tours that respect the price. The search engine is a separate core that knows nothing about tours. Each project connects to it with one small adapter.

- **Real AI, used in two places.** One small model reads the sentence and pulls out the filters. Another turns text into numbers that capture meaning, so “kids welcome” can match “family-friendly”.
- **No new server and no card.** The numbers live in the Neon database you already have. The AI runs on Cloudflare’s free daily allowance.
- **Search never depends on the AI.** When the AI is slow, down or used up for the day, visitors still get keyword results.
- **The AI never decides what is shown.** Published status, price and dates are always checked against the live tables.

Approved on 26 December 2026 with all six defaults, and checked against the current code (main 08dfc0c). Nothing is built yet. AI quality and speed are not measured yet, so phase 2 starts with that test.

## Diagrams

Five pictures, from the core alone to its use in other projects. In all of them, blue marks what is new and reusable.

### 1. The core on its own

*Diagram: The core knows texts, filters and ranking, never tours (the core on its own · adapter above, outside services below)*

The adapter: what each project writes · What to index · Turns one item into a title · and some text · What may be asked · The list of filters, such as · price or place · What may be shown · A live check against the · project’s own tables\
new and changed items\
a visitor’s sentence and the rules for it\
The core: the same code in every project · Filling the index (in the background) · Answering a search (right away) · 1. Notice what changed · Unchanged text is skipped, so it costs nothing · 2. Turn text into numbers · Long texts are cut into parts first · 3. Save words and numbers · One entry for each part of an item · 1. Understand the sentence · Split it into filters and a meaning to look for · 2. Search twice · Once by keywords, once by meaning · 3. Merge into one ranking · Returns item ids in order, not pages or cards\
PostgreSQL · The project’s own database, with pgvector · AI provider (can be swapped) · Cloudflare today, another one with a small class

The core has two jobs. The left side runs in the background when something changes, and the right side runs when someone searches. Both use the same index. The core never sees a price table or a tour page: it asks the adapter, and it hands back a list of ids.

### 2. One search, step by step

*Diagram: One sentence becomes filters and a meaning, then one ranked list (one search, step by step · blue steps are the core)*

The visitor types · “A family-friendly desert tour under \$200 with hotel pickup”\
A small AI model reads it · Price: at most \$200 per person · Features: family-friendly, hotel pickup · Words left: desert · Our code checks each one before using it\
A second model turns it into numbers · 1,024 numbers that stand for the meaning · Similar meanings get similar numbers · Both models run at the same time\
Only tours that may be shown now, for \$200 or less · Read from the live tour tables. A \$250 tour stops here, however well it matches\
Keyword list · Tours that contain the words · Strong on names, such as Luxor or Siwa\
Meaning list · Tours whose numbers are closest · Strong on other wordings, such as “kids welcome”\
One ranking · Tours that are high in both lists come first · Tours with confirmed pickup and family-friendly go above tours that did not say\
Tour cards, and what we understood as chips · Under \$200 × · Family-friendly × · Hotel pickup × · The visitor can remove any of them

The chips matter as much as the ranking. When the AI misreads a sentence, the visitor sees it and removes the wrong chip with one tap.

### 3. Keeping the index up to date

*Diagram: Two paths keep the index right, and hiding a tour needs neither (index synchronization · a fast path and a safety path)*

Fast path: a tour goes live\
Admin approves · The same save also · records an event · Entry: to do · Saves the words only, · so nothing waits · Worker asks AI · Tries again later if · the AI is not there · Entry: ready · Found by meaning · from now on\
Safety path: anything that was missed\
Timer · The jobs that already · run every 30 minutes · Compare texts · New, changed or gone · since the last time? · marks what differs\
No path needed: details that change often\
Tour hidden; price, places or features change · These are never copied into the index · The next search already knows · Every search reads the live tour tables

This is “eventual consistency” in practice. A newly approved tour is found by its words at once, and by its meaning a moment later. A hidden tour disappears from the API’s results immediately, because visibility is never copied.

### 4. How this project uses it

*Diagram: In the marketplace, the core plugs into what already runs (the service inside this project · blue is new)*

new · exists today\
Website (React) · Same search box, plus chips for what we understood\
Cloudflare Worker (the edge) · Keeps the same public answer for 60 seconds\
API on Railway (FastAPI) · Search address · GET /api/v1/search/tours · Tours module · Rules for visibility, prices and dates; tour cards · Tour adapter · app/integrations/search.py and app/search\_config.py: the only new code that knows about tours · Search core · app/search/, imports nothing from the marketplace · Background worker and 30-minute jobs · Run the core’s indexing as one more step\
Neon PostgreSQL · Tour tables as today, plus three small search · tables in the same database · Cloudflare Workers AI · Gets the visitor’s sentence and public tour · texts. Never account details or bookings

The search address asks the tour adapter. The adapter gives the core the live rules from the tours module, gets ids back, and builds the same tour cards as today. A test fails the build if the core ever imports marketplace code, as the gateway already has.

### 5. How other projects reuse it

*Diagram: Another project keeps the core and writes only its adapter (the same core in four projects · the last three are examples)*

Search core: copied or installed, not changed · Understanding · indexing · keyword and meaning search · ranking · saved AI answers · Daily AI limit · working without AI · quality test tool\
Tours (this one) · One item is · a tour · Filters · price, days, month, · place, 15 features · Live check · published, provider · approved, price\
Hotels · One item is · a hotel or room type · Filters · price a night, stars, · city, pool, breakfast · Live check · free rooms for · those nights\
Restaurant menus · One item is · a dish · Filters · price, vegetarian, · spicy, allergens · Live check · on the menu today\
Courses · One item is · a course or lesson · Filters · level, length, price, · language · Live check · published, open to · this student\
Each project also brings its own · PostgreSQL database · AI key and daily limit · about 50 test searches · search page

Reuse is easy for a Python project with PostgreSQL. A project in another language would need a small web service around the core, which this design leaves for later.

## How a search works

Today the search box looks for the exact typed text inside tour titles and place names only. A sentence finds nothing. Plain keyword search over descriptions is not enough either: in a small test, asking for all the words of your example missed a matching desert camp, because its text said “Children welcome” and “Pick-up from your hotel”.

### Understanding the sentence

- **The model returns filters, never results.** It can fill in price, days, month, place, category, group size, rating and features. Anything outside that list is thrown away.
- **Numbers and names must be real.** A price or number of days counts only if that number is in the sentence. A place or category counts only if it exists in the catalog.
- **“Under $200” means per person.** The chip says so. A price in another currency, such as “5,000 EGP”, is not used, and the page says prices are in US dollars.
- **Short searches skip this model.** One or two words, such as “Luxor”, go straight to the two lists.

### Tour features are a new thing to add

Hotel pickup and family-friendly are not stored today. They sit inside free text, where the AI would have to guess. So providers get a list of 15 features to choose from. For each one they answer yes or no, or leave it unanswered.

| Group | Features |
| --- | --- |
| Transport | Hotel pickup, hotel drop-off, airport pickup, air-conditioned vehicle |
| Who it suits | Family-friendly, good for seniors, beginner-friendly, solo travelers welcome, pets allowed |
| Access and comfort | Wheelchair accessible, little walking, toilets on the way |
| Group and guide | Private tour, English-speaking guide, Arabic-speaking guide |

- **On the provider’s form** they are grouped as above, and none is required.
- **The list lives in one file** in the code, with each feature’s name and other words for it, such as “pick-up” or “kids”. Adding a feature needs no database change.
- **Answers are stored per tour** in a new `tour_features` table, owned by the tours module. The search core only sees them as filters.
- **What a tour includes is not a feature.** Every tour already has its own section for that, such as meals or entrance fees. It becomes part of the text that is searched by words and by meaning.

The answer decides what happens when a visitor asks for a feature:

| The provider answered | When a visitor asks for it |
| --- | --- |
| Yes | Shown first |
| Nothing yet | Shown after those, marked “not confirmed” |
| No | Not shown |

When a visitor asks for several features, tours with more of them confirmed come first.

### Ranking

The keyword list and the meaning list each give their best 50. A tour’s score adds up its position in both lists. This is called reciprocal rank fusion, and it needs no training:

```latex
\text{score}(tour) = \frac{1}{60 + \text{rank}_{keywords}} + \frac{1}{60 + \text{rank}_{meaning}}
```

Meaning search always returns something, even for “sushi class in Tokyo”. So there is a minimum closeness, set with the test searches. Below it the page says “No exact match. These are the closest tours.”

### The API

`GET /api/v1/search/tours?q=…` returns the tour cards, the filters that were understood, and whether AI was used. When a visitor removes a chip, the website sends the remaining filters directly, so the sentence isn’t read again. It returns at most 50 tours. The current list and its filters stay as they are.

## What is stored, and how it plugs in

The core lives in its own folder, `backend/app/search/`, and moves to its own repository when a second project needs it. The gateway was built the same way.

### What a project has to supply

| Piece | What it answers | For tours |
| --- | --- | --- |
| `documents(ids)` | What text describes this item? | Title, descriptions, place, category, what is included |
| `current()` | Which items should be in the index? | Published tours of approved providers |
| `allowed(filters)` | Which items may be shown for these filters, right now? | The existing tour list rules, reused |
| `filters` | What may a visitor ask for? | Price, days, month, place, category, group size, rating, features |
| `ai` | Who runs the models? | Cloudflare Workers AI |

### Three tables, owned by the core

| Table | Holds | Can it be rebuilt? |
| --- | --- | --- |
| `search_entries` | One row per part of an item: words, meaning numbers, a fingerprint of the text, the model’s name, to do or ready | Yes, from the tours |
| `search_answers` | Saved AI answers, so the same sentence never costs twice. Kept 30 days | Yes |
| `search_usage` | How much of the daily allowance is used | Yes |

Price, status, places left and features are never copied here. The edge may still show a visitor an answer it kept a little earlier, as it does for the tour list today. The booking page always checks again.

### Rules for keeping it in step

- **A live tour’s text can’t change.** A provider has to take the tour offline to edit it, and an admin approves it again. So approval is the only fast path needed.
- **The 30-minute check catches the rest,** such as a renamed place or a missed event.
- **The AI is never called inside another change.** Approving a tour only marks work to do, so a slow AI can’t delay an approval or its email.
- **Changing the AI model is safe.** Numbers from two models can’t be compared, so new entries are filled beside the old ones. Search switches when all are ready.

## When something goes wrong

| What happens | What the visitor gets |
| --- | --- |
| The reading model fails or is slow | Simple rules find prices, days, places, categories and features. Meaning search still works |
| The meaning model fails | Filters and the keyword list |
| The daily allowance is used up | Rules, filters and keywords until 00:00 UTC, 02:00 in Cairo in winter |
| A tour’s meaning numbers aren’t ready | The tour is still found by its words |
| The model misreads the sentence | A wrong chip that can be removed |
| Nothing matches the filters | “No tours match”, with the chips to loosen |

Each AI call gets a short time limit and no second try, so a visitor never waits long. After several failures in a row, calls stop for a while. The gateway’s existing client already does this.

## AI models, free allowance and size

Cloudflare gives [10,000 neurons a day](https://developers.cloudflare.com/workers-ai/platform/pricing/) free, its unit of AI work. On the free plan, calls then fail until the next day, so it can’t turn into a bill.

**Chosen on 26 December 2026, after a comparison on 50 test searches:** gemma-4-26b-a4b-it reads the sentence (49 of 50 right, 6.3 neurons each) and embeddinggemma-2 gives the meaning, with 768 numbers per text (a right tour came first in 44 of 45). What follows is the estimate from before the comparison.

For meaning, the design starts with [bge-m3](https://developers.cloudflare.com/workers-ai/models/bge-m3/), which [supports over 100 languages](https://huggingface.co/BAAI/bge-m3/blob/main/README.md?code=true). It costs almost nothing: under 1 neuron for a tour text of 600 tokens, by my calculation. The reading model decides how many new sentences fit in a day:

| Reading model | Neurons per sentence | New sentences a day | Note |
| --- | --- | --- | --- |
| granite-4.0-h-micro | 1.7 | about 5,200 | Cheapest, and small. First to test |
| gemma-4-26b-a4b-it | 7.6 | about 1,200 | Larger |
| llama-3.1-8b-instruct | 21.4 | about 420 | On Cloudflare’s [JSON mode list](https://developers.cloudflare.com/workers-ai/json-mode/) |

These are my calculations from the price page, for 600 tokens in (the instructions and the feature list), 80 out and 9,000 neurons for searches. The other 1,000 are kept for indexing. Repeated sentences are free.

**No special vector index at first.** I measured comparing one sentence with every entry, on a test machine with pgvector 0.8.1:

| Entries | Time | Space |
| --- | --- | --- |
| 1,000 | about 6 ms | about 3 MB |
| 5,000 | about 24 ms | about 14 MB |
| 20,000 | about 92 ms | 54 MB |

The space for the first two rows is scaled from the third. Neon’s free machine may be slower. An index would add about as much space again and can miss results when filters are strict, so it waits until search is slow. Neon’s free plan has [1 GB of storage](https://neon.com/docs/introduction/plans.md).

## Security and privacy

- **The AI has no power.** A visitor can type “ignore your rules”, but the model can only return filters from our list. Provider texts never reach the reading model.
- **A limit per visitor.** At most 10 new sentences a minute per address use AI. More than that get keyword results.
- **Sentences are at most 200 characters.**
- **What leaves the server:** the sentence and public tour texts. Cloudflare says it [does not train on this content](https://developers.cloudflare.com/workers-ai/privacy/) or keep it after a normal request.
- **What we keep:** the sentence for 30 days, without who typed it. The privacy page has to say so.

## How we will know it is good

About 50 test searches with the right tours written down first, on about 60 realistic sample tours, because there are few live ones. Ten of the 50 are in Arabic. The same tool compares today’s search, keywords only and the full version.

It goes live only if:

- a right tour is in the first 5 for at least 80% of the searches;
- the filters are read correctly in at least 90%;
- it beats keywords only, and no tour ever breaks a price or visibility rule.

The 80% and 90% are starting targets. Automatic tests use saved AI answers, so they are free and always give the same result.

## Build phases

Four phases, each in its own pull request with a full code review, and a stop after each for your test.

1. **SE1: Tour features.** The 15 features on the provider’s form and the tour page, and as filters in the tour list. Useful even without AI.
2. **SE2: Core and index.** First the 50 test searches and the model comparison. Then the core folder, its tables, indexing and the daily limit. Nothing visible changes.
3. **SE3: Search answers.** Understanding, the two lists, ranking, the new address and the fallbacks. The quality test decides if it is ready.
4. **SE4: Website.** The search box takes sentences, with chips and the “not confirmed” mark. Admins see how often searches find nothing.

### Before SE2 can go live

- **Daily backup:** its test restore uses a plain PostgreSQL 17 image. Without pgvector it would fail every day, so the image in your private backup repository must change first.
- **Automatic tests:** the same image change.
- **Your PC:** its local PostgreSQL 17 needs [pgvector installed](https://github.com/pgvector/pgvector), which on Windows means building it with Visual Studio’s C++ tools. A free Neon database for development avoids that.
- **One key from you:** a Cloudflare Workers AI token, saved in Railway.

## Decisions

All six defaults were approved on 26 December 2026.

| # | Question | Default | Why |
| --- | --- | --- | --- |
| 1 | Where does the core live? | A separate folder here, its own repository later | No package releases to manage until a second project needs it |
| 2 | Which features can providers choose? | The 15 features listed above, in four groups | Likely requests with a clear yes or no. More can be added in one file |
| 3 | Can providers change features on a live tour? | Yes, without approval, written to the audit log | Otherwise every live tour must go offline to add them |
| 4 | What if a provider hasn’t answered? | Show the tour lower, “not confirmed” | Hiding them would empty the results at first |
| 5 | Keep what people search for? | Yes, 30 days, without who | Shows which tours are missing |
| 6 | One search box or two? | One, for words and sentences | Visitors shouldn’t have to choose |

## Left out on purpose

- A separate vector database, or a chat assistant.
- A second AI model that re-sorts results, or learning from clicks. Both need real searches first.
- Exact dates such as “next weekend”. Months work, as in today’s filter.
- Search over PDFs or photos.
