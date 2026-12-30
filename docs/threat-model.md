# Threat model

How this API could be abused, what stops it, and which test proves it. The questions come from
section G of the [playbook](reference/API_Development_Practical_Playbook.md). Test paths are below
`backend/tests/`. Update this file when a new kind of operation or input is added.

## What is worth protecting

- Accounts: passwords, access tokens, refresh tokens, reset codes.
- Personal data: emails and phone numbers of travelers and providers, notes on bookings.
- Trust in the marketplace: only approved providers sell, places are never oversold, ratings are real.
- The service itself: one small server and one small database.

## The questions

### Can someone change an id and reach another user's record?

Services load bookings and tours together with the owner's id, so someone else's object is a
`404`, exactly as if it did not exist. Every operation that takes such an id is called by the owner
and by a stranger in `security/test_access_matrix.py`. Ids are UUIDs, but nothing relies on them
being hard to guess.

### Can a normal user call an administrative function?

Roles are checked before anything else, on the account in the database and not on the role inside
the token. All callers times all operations are tested in `security/test_access_matrix.py`, and a new
operation fails that test until it is added to the [matrix](authorization-matrix.md). Admins are only
created with `scripts/create_admin.py`, and registration cannot ask for the role.

### Can a client set fields it should only read?

Request models reject unknown fields, so `status`, `total_price`, `role` or `average_rating` in a body
is a `422`. Prices of a booking are copied from the tour by the server.

### Can a suspended account or provider still act?

A suspended account is refused on its next request, even with a valid access token, and its
sessions are ended for good: after a reactivation the person signs in again. Suspending a provider takes the tours offline and closes pending
requests in one transaction. Answers and suspensions lock the same row, so neither slips past the
other (`integration/test_suspension_race.py`, `integration/test_admin_users.py`).

### Can an attacker send an expensive request?

| Input                                              | Limit                                                                                                                              |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| JSON body                                          | 1 MB, counted while it arrives                                                                                                     |
| Image                                              | 5 MB, and 40 megapixels (JPEG; 24 if progressive, with at most 64 scans) or 16 (PNG, WebP), checked before decoding. One at a time |
| Lists                                              | at most 100 items per page, with keyset cursors                                                                                    |
| Forgotten passwords, per email                     | 5 per hour and 10 per 24 hours. More are ignored silently                                                                          |
| Forgotten passwords, all emails together           | 50 per 24 hours, counted in the database. More are not sent, and `ALERT_EMAIL` hears about it                                      |
| Forgotten passwords, per address                   | 20 per 24 hours, besides the limit per minute                                                                                      |
| Login, register, reset password                    | at most 8 wait for the password check, then `503 SERVER_BUSY`                                                                      |
| Login                                              | per minute: 5 per address and email, 10 per email, 30 per address                                                                  |
| Register, forgot password, reset password, refresh | per minute and address: 5, 3, 10, 30                                                                                               |
| Searching tours                                    | 120 per minute and address                                                                                                         |
| Sentence searches that need a new AI answer        | 10 per minute and 100 per day and address, 9,000 neurons a day for all. Above it: search without the AI                            |
| Image uploads                                      | 20 per minute and user                                                                                                             |
| Booking requests                                   | 10 per minute and user, and 10 waiting for an answer at once (platform setting)                                                    |
| Every API route                                    | 300 per minute and address when signed out, 600 per user when signed in, and 120 writes per minute (gateway defaults)              |
| Error reports from browsers                         | 10 per minute and address, 2,000 per day for all, 2 KB. Never touches the database                                                 |
| Requests at once                                   | 64 inside the app, 16 from one address; more get `503 SERVER_BUSY` with `Retry-After` at once                                      |
| Time                                               | 15 seconds per request (the tick 55), then `504 TIMEOUT` and a rollback; statements stop a second earlier                          |
| Address and headers                                | 32 KB address, 50 query parameters, 16 KB of headers; API bodies must be JSON (`415`)                                              |

Requests with missing or wrong fields count too (`integration/test_hardening.py`). A body that is not
JSON at all is refused before it is counted, and before any other work.
Passwords have a maximum length, so hashing cannot be made slow.

### Can input reach SQL, a shell, a template or a URL?

All SQL goes through SQLAlchemy with bound parameters, and `%` and `_` in searches are escaped. There
are no templates and no shell commands, and file names of uploads are never used. Stored text
is returned as JSON, and the website escapes it like any other text.

### Can the server be made to call an internal address?

It makes no requests to addresses that users send. Logos are uploads,
not addresses, and the website shows pictures from its own storage only (`img-src`).

### Can uploads carry something harmful?

Uploads go through the media service ([README](media/README.md)). The raw file lands in a
**private** bucket only (`raw/{id}`), with a presigned form that limits its type and size and
expires after 10 minutes. The worker then recognises images by their content (never the name or
the declared type), decodes them under pixel limits, and writes WebP versions without metadata to
the public bucket. The raw file is deleted afterwards. Nothing a user sent is ever served as it
was sent: a JPEG with HTML appended, EXIF GPS, an SVG, or HTML called a PNG all end up either
re-encoded or `failed` (tests in `tests/security/test_media_files.py`). Keys are random and never
hold a file name. Files are served with `nosniff`.

- **Size**, three times: the website, the bucket's form policy, and a HEAD on complete that must
  match the announced size exactly. Pixels are limited in Pillow (bombs fail as
  `too_many_pixels`).
- **Quota exhaustion**: each owner has a quota per purpose (500 MB of tour photos), and starting
  an upload is limited to 30 a minute per user. The quota counts what may still take space: the
  announced size while a form works, and removed files until they are deleted. At 90% of the
  storage, uploads with a quota stop, and a purpose that no feature uses is closed. Uploads that
  never complete are removed after an hour, unused ones after 24 hours, by the scheduled cleanup.
- **Presign replay**: a form is for one key, `raw/{media_id}`, of the caller's own item, for 10
  minutes. It takes no more than the announced size. A file sent again after processing is never
  read, and the cleanup removes it.
- **Private files** (PDF documents, checked by signature) stay in the private bucket and are only
  served through 10-minute links after an access check, as downloads.

### Can someone stay signed in with a stolen token?

Access tokens last 15 minutes. Refresh tokens are stored hashed, change on every use, and live in
an `HttpOnly` cookie limited to `/api/v1/auth`. When an old one comes back, the whole session is
revoked (`security/test_refresh.py`). That holds until a week after the old token expired: then it is
deleted, and only refused (`integration/test_sign_in_cleanup.py`). Resetting a password ends all sessions at
once, including access tokens that have not expired, and every other reset code
(`integration/test_review_fixes.py`). Logging out ends the refresh token, while the access token runs
out by itself.

Since G2 every access token names its session (`sid`), and the session row is checked on each
request: ending a session from the profile page, or an admin ending all of someone's, refuses its
access tokens at once with `401 SESSION_ENDED`. Sessions end 90 days after sign-in however active
(`integration/test_sessions.py`). Signing keys sit in a ring with ids, so a key can be replaced
without signing anyone out.

### Can someone take over an account through Google sign-in?

The website sends Google's ID token; the API checks its signature against Google's published keys,
the issuer, the audience (our client id), the expiry, a single-use nonce from an `HttpOnly` cookie,
and that Google verified the email (`unit/gateway/test_google.py`). A Google account whose email
matches an existing account is **not** joined to it automatically (`409
ACCOUNT_EXISTS_LINK_REQUIRED`): the owner must sign in with their password first and link Google
from the profile page (`403 PASSWORD_SIGN_IN_REQUIRED` otherwise). Linking asks for the password
again and emails the owner. The last way to sign in can't be removed (`409 LAST_SIGN_IN_METHOD`).
Disconnecting Google signs out the devices that used it.

A password reset disconnects a Google account whose email is not the account's own, and emails the
owner. One with the same email stays: Google checked that it belongs to that address. Accounts made
with Google are always travelers. Admins can't connect or use Google (`403 ADMIN_PASSWORD_ONLY`),
and resetting an admin's password removes any Google account
(`integration/test_google_signin.py`, `integration/test_create_admin.py`).

### What if an API key leaks?

Keys are shown once and stored as SHA-256 hashes; lookup is by a short prefix and the compare is
constant time. Each key has only the scopes it needs (`jobs:run`, `metrics:read`, `edge:config`), may
expire, and can be revoked by an admin at once; creating and revoking are audited and use is
logged with the key id (`integration/test_api_keys.py`). A key never reaches people's data: no
route that serves user records accepts one.

### Can someone get around a limit by making up an address?

Visitors reach the API through the website's server on Cloudflare, which sends their address and a
secret. The API ignores the address without the right secret, and then uses the one Railway's edge
writes. The website's server removes both headers, and every other one that names an address or the
edge, from what a visitor sends (`unit/test_client_ip.py`, `security/test_limits.py`, and
`frontend/worker/index.test.ts`).
The secret can change without downtime: `EDGE_SECRETS` holds the current and the previous one, and
each is compared in constant time (`security/test_edge_trust.py`).

### Can someone skip the website's server and call the API directly?

The Railway address is public. The gateway marks every request that carries the edge secret. With
`ORIGIN_LOCK=enforce` a direct API call gets `403 EDGE_REQUIRED`; with `report` it is served, logged
as `origin_direct_call` and counted in `gateway_rejections_total{reason="origin_report"}`. Health,
readiness, metrics and the tick (each with its token or key), the docs and calls with a working API
key stay open directly (`security/test_edge_trust.py`). The browser journeys run with the lock on.
Rate limits, the block list and every auth check apply either way.

### Can the edge show one person's data to another?

It keeps only answers that the API marks as public (`cache_public()` on the tour, category,
destination and review lists), only for requests without credentials, never under `/api/v1/auth/`,
never with a cookie and never an error. Everything else is `no-store`
(`integration/test_gateway_edge.py`, `frontend/worker/index.test.ts`). A tour that is hidden or
changed can still be seen by visitors who are not signed in for up to a minute.

### Can a robot create accounts or guess passwords?

With Turnstile on, registering and "Forgot password" need a token that shows a person, and so does
signing in from an address with three wrong passwords in 15 minutes. A token counts once. The rate
limits and the temporary block of an address apply as well. The check fails open: if Turnstile is
down, people get through with only the rate limits, and `human_check_skipped` is logged
(`unit/gateway/test_human.py`).

### Can the API's documentation page act for a visitor?

`/docs` also opens on the website's address, where a script could use the visitor's session. The page
may only run one exact version of Swagger UI, checked by its hash, and may only call the API it came
from.

### Can a flood or a slow request take the API down?

At most 64 requests are inside the app at once; the next get `503 SERVER_BUSY` immediately instead of
queueing for the small database pool, and health checks are always answered. Every request has a
deadline: past it the handler is cancelled, its transaction rolls back and its row locks are freed
(`integration/test_gateway_deadline.py`). Postgres stops a statement one second before the deadline,
and a full connection pool answers `503` instead of `500`. Admins can block an address or network
(`/api/v1/admin/blocks`); an address that keeps hitting the sign-in limits (20 refusals in an hour) is
blocked for an hour by itself, audited as the system.

### Can someone replay another user's answer with an Idempotency-Key?

No. Records are kept per caller, scope and key, so the same key from someone else runs as a new
request (`integration/test_gateway_idempotency.py`). The stored body is the answer that caller already
received. The same key with another body is refused (`422 IDEMPOTENCY_KEY_REUSED`); a key still
running answers `409 IDEMPOTENCY_IN_PROGRESS`; a 5xx, 401, 403, 422 or 429 drops the record so a retry runs
again. Each caller keeps their 500 newest records at most. Records expire after 24 hours and the tick
deletes them. A caller who is not signed in, or whose API key was not checked, gets no record.

### Can text or a link from a provider run code in a visitor's browser?

React escapes all text, and nothing is inserted as HTML. The website's content security policy
allows scripts from its own address only (`frontend/public/_headers`). Logos load only from `https`
addresses, without telling that website which page the visitor is on.

### Can another website use a visitor's session?

Only the addresses in `CORS_ORIGINS` may call the API with cookies. Without the setting there are
none, and when hosted they must be `https`.

### Can the emails be used against strangers?

Booking emails only go to the address of an account, never to the contact address typed into a
booking. The provider's email does not contain the traveler's name or contact details. That also goes
for the emails about a booking that an admin cancelled or a suspension ended. A traveler who cancels
gets a receipt at the address of their account. When an admin cancels, both sides then read the
reason the admin typed for the cancellation. The same goes for the reason of a provider who cancels,
and they can cancel 10 bookings a minute (`integration/test_provider_cancellation.py`). A traveler's
actions can cause at most 20 emails a day, to everybody together, and one address gets at most 50
(`integration/test_closing_emails.py`). So one person can't flood an inbox or use up the emails that
password resets need. Over the limit, the notification still appears on the website.

### Can someone find out who has an account?

Login gives the same answer, in the same time, for an unknown email and a wrong password. Forgotten
passwords always answer `202`, and the email is sent after the answer, so its timing is the same. Registration does say that an email is taken. That is a
deliberate trade for a usable form, slowed down by the rate limit.

### Can places be oversold, or a rating be faked?

Bookings, cancellations and the automatic closing lock the tour date, and the database checks the
result. A review needs a completed booking of one's own, and there is one per traveler and tour. The rating
counts only confirmed travelers, who paid online with real money or sign in with Google, so a
provider can't raise it with new accounts of their own. Both are
tested with simultaneous requests (`integration/test_booking_races.py`,
`integration/test_review_races.py`).

### Can a traveler be charged a penalty they never saw?

The terms are copied onto the booking when it is made, so changing a policy or a tour later changes
nothing for it. To cancel, the traveler sends the amount they were shown, and any other amount than the
present one is refused (`integration/test_cancellation_penalty.py`). A provider can change the policy
of a live tour, so the website sends the policy it showed with the booking request, and the API refuses
when the tour has another one by now (`integration/test_cancellation_choice.py`). Only an admin makes
policies, and nobody can change their rules afterwards. Only the server computes it, from
its own clock. Percentage and amount are saved, and are in the audit log with who cancelled. The
website charges no penalties yet.

### Can someone make a booking look paid?

Not without Paymob's secret. Only two things confirm a booking: a message signed with HMAC-SHA512,
compared in constant time, and Paymob's own answer when we ask it. The address a traveler comes back
to is open to everybody, so what it says is ignored. A message is matched by the order number, which
is signed, and never by our own reference, which isn't. Paymob signs its values one after another
without anything between them, so each must also have its documented type and form: then one signature
fits one message. Its amount, currency, integration and mode
have to be the ones we asked for, so a payment of one pound, or a test card on a live platform,
confirms nothing. Each message counts once, and the same one again changes nothing
(`unit/test_paymob.py`, `integration/test_payments.py`, `integration/test_payment_races.py`). The amount
is computed on the server, from the booking's price and a stored rate.

The callback address is open, without the limits per address and the block list, because Paymob's
messages must always arrive. It takes at most 64 KB, and does no database work before the signature is
checked. The app's limit of 64 requests at once still protects the rest. A fake gateway exists for
tests, and a hosted API refuses to start with it (`unit/test_config.py`).

### Can a payment be lost, or taken twice?

A message can be late or never come. So Paymob is asked when the traveler comes back, before a second
link is made, before an unpaid booking expires, and once more after every payment page has ended, also
when its booking was cancelled. One link is open at a time. If money still arrives
twice, or for a booking that has closed, it goes back. Before a second payment is returned, Paymob is
asked whether the first one is really there (`integration/test_refund_step.py`).

### What does the payment data say about people?

We never see a card number: it is typed on Paymob's page. Paymob gets the traveler's name, email, phone
number and what they pay for, which the privacy page says. Of a message we keep the order, the
transaction, the amount and the signature, and none of the rest. Keys, links to payment pages and
message bodies are never logged. A link is deleted once its payment is over, and admins don't see it.

### Can errors, logs or metrics reveal something?

Unexpected errors answer `500 INTERNAL_ERROR` with a request id and nothing else. Logs have no
bodies, tokens or full emails, and the values in database errors are removed
(`integration/test_errors.py`). `/metrics` needs a token when hosted. It has counts per route only.
Reviews show a first name and an initial. Providers see a traveler's email and phone number only
after they accept, and travelers see the provider's only if the platform setting allows it.

Grafana Cloud gets measurements, traces, warnings and errors. Spans hold the route's pattern and the
table of a query, never an address, SQL, a value or the message of an error (`unit/gateway/test_tracing.py`,
`integration/test_tracing.py`). A log line is sent with a list of allowed fields, each one word, and its
traceback without the messages (`unit/test_logging.py`, `unit/test_telemetry.py`).

### Can somebody misuse the reports of browsers?

`POST /api/v1/website-errors` is open to everybody. It takes only names of our own code: a message, an address
with an id or an email is a `422`. It writes one log line, never to the database, and is limited per
address and per day (`integration/test_website_errors.py`). Made-up reports can cause a false alert.

### Are there forgotten or debug endpoints?

Every operation must be in the matrix, or the tests fail. `/docs` and `/openapi.json` are public
on purpose: they describe the API and contain no data.

### Can an admin do damage without a trace?

Every change by an admin is written to the audit log in the same transaction, with the person, the
time, the address and the request id. The API cannot change or delete audit events, and a trigger in
the database refuses it too, except in the transactions of the retention and seal jobs
(`integration/test_audit_guard.py`). Someone with the database password could still remove the
trigger, so every entry is also sealed into a hash chain a few minutes after it is written, and the
scheduled jobs print the chain's head in the GitHub Actions log. "Check integrity" on the Audit log
page finds a changed or removed entry, and rewriting the whole chain no longer matches the heads in
that log (`integration/test_audit_seal.py`, [the chain](audit/README.md#tamper-evidence)). Sign-ups, logins, password resets and profile changes are recorded too. Admins cannot
suspend themselves, so the platform always keeps an active one.

### Does the audit log keep personal data?

As little as possible. Emails and phone numbers show only as changed, and nothing that a traveler or
provider typed is copied. The reason an admin types for a suspension, rejection or hiding is kept as
a `note`, which only admins can read; the contract refuses a note on any other action
(`unit/test_audit_contract.py`). Addresses and browsers are wiped after 90 days, logins and password
resets are deleted after 90 days, and everything else after 2 years
([retention](audit/README.md#retention)).

### Can the analytics data say who someone is?

It is made so that it can't. Events hold numbers, fixed choices, ids of tours and dates, and
text only if it fits a strict pattern, such as a place's short name; the code refuses to start with
any other property (`unit/test_analytics_contract.py`). There is no address, browser, account, email
or booking id in any analytics table (`integration/test_analytics.py` searches them all). Visits are
counted with a code made from the address, the browser and a secret of that day. The secret is
deleted by the first scheduled run more than an hour after the day ends. Until then, someone with
the whole database could test guesses against the codes, and Neon's restore window can hold the
secret for 6 hours more. The daily backups leave it out. A booking's event has the time it happened, so someone who can read the
bookings as well could match the two; they would learn nothing the booking doesn't say. The browser's
`booking_sent` is a stronger link: whoever can read the whole database could find the booking made in the
same second for the same date and group, and from its visit code what else that browser looked at on that
one day. The code never does this, no report shows single events, and after 90 days they are gone.

The website sends events without the access token or a cookie (`src/analytics/website.test.tsx`), and nothing
once somebody switched counting off or the browser asks for it (`src/analytics/core/core.test.ts`).

### Can someone fake visits, or use them to fill the database?

`POST /analytics/events` is open to everyone, so faked visits are possible and its numbers never
decide about money by themselves. An address may send 60 calls a minute and everyone together 6,000 a
day, each at most 20 events and 16 KB. Unknown events, tours that are not public and obvious robots
are dropped, the server's own price and places replace what the browser says, and a visit with more
than 300 events in a day is left out of the totals. A place or category that doesn't exist is kept as
"other", so made-up ones get no totals of their own. Over 600,000 raw events the oldest go early; the
totals stay. Someone who uses up the daily limit stops the counting of visits for that day, and
nothing else: bookings are counted on the server. The country is believed only from the edge, which
removes what a visitor sends (`frontend/worker/index.test.ts`).

### Can a provider see another's numbers?

No. The owner of a report comes only from the sign-in, and every query of a provider's report has it as a
condition. A tour of somebody else answers `404`, like one that doesn't exist
(`integration/test_analytics.py`, `integration/test_analytics_reports.py`). Sources, countries, devices and
searches are for admins only, and groups of under 5 visits have no name there.

### Can analytics break a booking or its emails?

No. The subscriber writes in a savepoint of its own and every error ends there, so the emails about
the same event still go out (`integration/test_analytics.py` breaks it in three ways). Its scheduled
jobs run last. `ANALYTICS=off` stops all collecting.

### Can the backups leak what the database protects?

The daily copy holds everything: emails, phone numbers, password hashes. It is encrypted (AES-256)
before it leaves the machine that makes it, and kept in a private repository, never in this public one,
whose run files anyone signed in to GitHub can download. The account it reads with cannot change
anything. Whoever controls the owner's GitHub account can read the copies, because the passphrase is a
secret of the same repository: two-factor sign-in there matters. A deleted account or booking stays in
the copies for up to 30 days. Each copy is restored and compared before it is kept
([backups](runbooks/backups.md)).

A copy is older than the live database, so a restore could give people back what was taken from them.
`restore.sh` ends every session and reset code. Passwords, suspensions and API keys that changed since
the copy are changed again by hand: the runbook has the query.

### Could the API or the backup send the database password to somebody else?

Both check the server's certificate and its name, and stop before the password when they don't fit
(`unit/test_database_server.py`). Neon's own address asks only for encryption, which would not notice.

### Can someone redirect a provider's payouts, or read their bank account?

Bank accounts are encrypted before they reach the database, with a key that is only in the server's
settings. So a copy of the database or a backup shows the last four characters
(`unit/test_payout_vault.py`). The provider's own page never shows the rest either, so a stolen sign-in
can't read it. Entering another account needs the password again, ten times a day at most. Then the
provider gets an email that they can't turn off and that no daily cap holds back, and nothing is paid out
for 3 days. With real money an admin can't open the new account before that either. After it an admin can read the whole account to send the money, and each look is
in the audit log before the answer leaves (`integration/test_earnings.py`). No account is ever logged.

### Can somebody change what a provider is owed?

Only through a booking or a refund. Every movement of money is a row that the database refuses to change
or delete, balances are sums of these rows, and a daily check compares them with the payments. An admin
can shorten the wait before a payout, but with real payments never below 14 days.

### Can a payout be paid twice, faked or read by others?

A booking can be in one open payout at a time, under a lock and a unique key, also with two admins at once
(`integration/test_payout_races.py`). Every step is in the audit log. A receipt can't be edited, and its numbers
have no gaps, so a missing one shows. A provider reads only their own receipts; drafts and others' answer 404. A
receipt shows the last four characters of the account and no traveler. The bank's confirmation is a private
file with links that last 10 minutes, for admins and that provider (`integration/test_payouts.py`). An admin who
records a transfer that never happened isn't stopped by the site: the provider's answer is the check.

### Can someone push another provider's prices up or down?

Only suggestions, and only so far. No price changes without the provider pressing "Use"
(`integration/test_price_suggestions.py`). Requests that wait for an answer don't count as sold, so a rival
would need bookings that the provider accepted, two of them or more. Page views aren't used at all. A
false low price counts as one voice among at least five approved providers, however many tours it has, and
moves a suggestion by 5%. All reasons together stay within 15% in 30 days. Five providers who agree could
still move it by that 5%.

### Do price suggestions tell a provider about others?

Only the middle price of similar tours, rounded, and only from five other providers or more. It is made from
prices that anyone sees on the site, never from their bookings or places
(`integration/test_pricing_facts.py`). A suggestion of somebody else's date answers `404`. The lowest price a
provider sets is shown to them only, and stays out of the audit log.

### What happens to a sentence that a visitor searches with?

It goes to Cloudflare Workers AI and is saved for 30 days with the AI's answer, without who asked. Sentences
can be in the address of the page, as words in a search always were, and that address isn't sent to other sites.
Admins read the most frequent ones that found nothing (`integration/test_search_report.py`). Sentences
with an email address or a long number are not saved, also not by the website's cache. No log line of the API or of the website's Worker holds one (`observability` in `frontend/wrangler.jsonc`), and backups leave them out
(`integration/test_search_answers.py`, `integration/test_search_api.py`). The AI's answer is treated like
input from a stranger: only known filters within their limits are used, and which tours may be shown is
decided by the database alone (`unit/search/test_reading.py`, `integration/test_search_lists.py`).

## Known gaps

| Gap                                                                         | What it means                                                                                                                                                  | Plan                                                                                                                                                                                                                                                                                                                                                  |
| --------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Rate limits and breakers are kept in memory                                 | They restart with the server and are per copy                                                                                                                  | One copy for now. With two, `RATE_LIMIT_STORE=postgres` counts together what protects passwords, emails and money ([how](runbooks/copies.md))                                                                                                                                                                                                         |
| The origin lock and the bot check are settings                              | Until `ORIGIN_LOCK=enforce` and the Turnstile keys are set, direct calls are only counted and forms have only rate limits                                      | Turned on by hand after the G3 deploy ([how](runbooks/deploy.md#the-origin-lock))                                                                                                                                                                                                                                                                     |
| The edge's limits are approximate                                           | They count per Cloudflare location                                                                                                                             | They only stop floods. The API counts every request                                                                                                                                                                                                                                                                                                   |
| Emails come from a personal Gmail account, through a script anyone can call | The script only acts with the right key, and can only send. With a leaked key, someone could send emails as that account. There are 100 a day                  | Use a domain and Mailjet before launch                                                                                                                                                                                                                                                                                                                |
| Emails are sent once, after the response                                    | One that fails, or is cut off by a restart, is only logged                                                                                                     | Queue them in the database when they matter more                                                                                                                                                                                                                                                                                                      |
| Email addresses are not verified                                            | Someone can register with an address that is not theirs                                                                                                        | After the MVP                                                                                                                                                                                                                                                                                                                                         |
| An approved provider may rename their business                              | The new name is not reviewed, but the audit log keeps the old one                                                                                              | Accepted by Ahmed on 2026-12-11. Admins can suspend                                                                                                                                                                                                                                                                                                   |
| Old sessions and reset codes stay in the database                           | The tables grow slowly. They hold hashes only                                                                                                                  | Delete expired rows on a schedule after the MVP                                                                                                                                                                                                                                                                                                       |
| Google sign-in depends on Google's keys being reachable                     | If Google's key endpoint is down and the cached keys are stale, Google sign-in fails; password sign-in still works                                             | The keys are cached as Google says and fetched through a circuit breaker                                                                                                                                                                                                                                                                              |
| Admins sign in with a password only                                         | A stolen admin password is enough                                                                                                                              | Second factor after the MVP                                                                                                                                                                                                                                                                                                                           |
| Photos have no second copy                                                  | A photo deleted by mistake, or a lost Neon account, loses it. The database copy only holds their addresses                                                     | Providers can upload again. Copy the bucket too before there are many                                                                                                                                                                                                                                                                                 |
| Documents are not scanned for viruses                                       | A PDF passes if it starts with `%PDF-`                                                                                                                         | Served only as downloads, privately. A scanner needs ~1 GB of memory                                                                                                                                                                                                                                                                                  |
| A traveler can report a problem to stop a booking from completing           | Someone could hold their bookings to annoy a provider                                                                                                          | 5 reports an hour per traveler. Only on their own bookings, only after the start and until 14 days after it was closed, unless an admin completed it. The provider can complete it only once the tour has ended. Admins see every held booking under **Needs attention** and decide; the note is kept out of the audit log and away from the provider |
| A provider can mark a traveler as a no-show who came                        | The traveler loses the review, and later perhaps a refund                                                                                                      | The traveler is emailed at once and can report a problem for 14 days. An admin can correct it (no-show ↔ completed), and the audit log keeps who did what                                                                                                                                                                                             |
| Paymob has no key against sending a refund twice                            | A refund whose answer got lost could be sent again                                                                                                             | Before every try we ask Paymob how much of the payment went back. It is sent only when that is exactly what we know of; anything else waits for an admin ([ADR 13](adr/0013-payments.md))                                                                                                                                                             |
| One admin can refund any payment in full                                    | A stolen admin account could return money to travelers, never to another card                                                                                  | Every refund needs a reason, is in the audit log with who asked for it, and is emailed to the traveler. Second factor for admins after the MVP                                                                                                                                                                                                        |
| The exchange rate comes from one free service                               | A wrong rate would charge too little or too much                                                                                                               | A change of more than 20% waits for an admin, and the rate is shown before paying                                                                                                                                                                                                                                                                     |
| Tour times depend on the server's clock and the `tzdata` package            | A wrong clock opens or closes bookings at the wrong moment; an old `tzdata` shows the wrong hour after a country changes its clocks. No trust boundary changes | Hosts keep their clocks synced. `tzdata` is pinned and updated with the other dependencies; the `tour_times_refresh` job then moves dates that haven't started ([ADR 9](adr/0009-booking-time-model.md))                                                                                                                                              |
| A file left in a bucket after a crash                                       | The worker saves versions before it records them; a crash in between leaves files no row names                                                                 | The next run makes the same keys again. A weekly orphan report comes in M2                                                                                                                                                                                                                                                                            |
