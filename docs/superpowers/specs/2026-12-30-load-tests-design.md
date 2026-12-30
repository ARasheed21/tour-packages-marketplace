# Load tests design (reliability phase 2)

Approved by Ahmed on 2026-12-29 as part of the five reliability phases. This page holds the details for building it.

**Goal.** A graph that shows where the system stops coping, the cause with evidence, and what one fix gained.

## The lab

The real API image, limited to Railway's Free plan (1 CPU, 0.5 GB), on a GitHub machine with 4 CPUs. Never the live site: a test would use up Neon's hours and Railway's $5.

| Part | In the lab | Live |
| --- | --- | --- |
| API | The Docker image, 1 CPU, 0.5 GB, one copy | The same image on Railway |
| Database | Postgres 17 with pgvector, 1 CPU, 1 GB | Neon Postgres 17, 0.25 to 2 CPUs |
| Way to the database | Toxiproxy adds a delay to every answer | Railway (EU West) to Neon (Frankfurt) |
| AI, traces | One stand-in for both, on the lab's own network | Cloudflare Workers AI, Grafana Cloud |
| Visitors | k6 with an address for each, sent with the edge's secret | Cloudflare's Worker |

The delay is set so that `/ready` minus `/health` takes as long as it does live. On 2026-12-30 that was about 65 ms.

The data is about what a site with 10,000 visits a day would have: 2,000 tours with 40 dates each, 10,000 people, 60,000 bookings and 15,000 reviews.

## The tests

| Test | Question | It passes when |
| --- | --- | --- |
| `mixed`: 20 requests a second | Does it meet the targets? | Under 0.5% server errors, 95% of the tour lists and of the tour pages under 500 ms, all requests sent on time |
| `steps`: more every 25 seconds, from 10 to 100 | Where is the limit, and does it refuse politely? | At the end it still gives at least 70% of its best number of good answers a second. The report shows how many were broken instead of refused |
| `last-places`: 200 people, 10 places | Are exactly 10 sold? | 10 bookings, 190 polite refusals |
| `soak`: 30 minutes | Does memory grow? | Under 10% more in the last third than in the middle one |
| `spike`: from 10 to 50 requests a second for 30 seconds | How long until it is normal? | Within the targets again after 30 seconds |

After each test one query checks that the places taken on every date equal its open bookings and never exceed its capacity.

The mix, by request: tour list 40%, tour page 15%, its dates 10%, its reviews 5%, categories, destinations and features 15%, sentence search 5%, own bookings and profile 6%, sign-in 1%, booking 3%. In front of the API the website's edge keeps public answers for 60 seconds, so live the API sees fewer of the public ones than visitors ask for. The mix is meant to be harder than live.

The goal of the reliability design is 50 mixed requests a second. The limit is now about there, and GitHub's machines differ. So the weekly test asks for 20 a second, which has to hold on any of them. `steps` looks for the limit.

## Choices

- **A fixed arrival rate, not a fixed number of visitors.** With a fixed number a slow server also slows the test down and hides the problem ("coordinated omission").
- **Medians of three runs,** and old and new code in turn on the same machine. GitHub's machines differ, so a difference under 10% doesn't count, and numbers of two different runs are never compared.
- **k6 instead of Locust.** It uses less CPU on the shared machine, so that it doesn't become the bottleneck itself. Every report says how much CPU it had left.
- **Not on each pull request.** The noise would cause false alarms. A short version runs weekly, and when the lab itself changes. A branch whose name starts with `load/` gets the full comparison with `main`.
- **Only the largest bottleneck is fixed.** The profile decides which.
