"""The marketplace's named rate limits, as gateway policies. Same numbers as before the gateway
(GW§6.7); every API route also has the gateway's default limits.

The audit and media modules keep theirs (AUDIT_VERIFY, MEDIA_UPLOAD) in their own routers, so
they can be copied without this file.

`shared`: what must not double with a second copy of the API. Those that only stop floods are
counted by each copy, because they are on every page."""

from app.gateway import Key, RatePolicy

# Sign-in and account recovery: exact (moving window), and repeated refusals of one address
# count towards a temporary block.
LOGIN = RatePolicy(
    "login", "5/minute", algorithm="moving", auto_block=True, shared=True
)  # per IP + email
LOGIN_PER_EMAIL = RatePolicy("login-email", "10/minute", algorithm="moving", shared=True)  # any IP
# Any email, also when the body is invalid.
LOGIN_PER_IP = RatePolicy("login-ip", "30/minute", algorithm="moving", auto_block=True, shared=True)
REGISTER = RatePolicy("register", "5/minute", algorithm="moving", auto_block=True, shared=True)
FORGOT_PASSWORD = RatePolicy("forgot", "3/minute", algorithm="moving", auto_block=True, shared=True)
# Real people on a shared address stay far below it. Refusals here do not block the address.
FORGOT_PASSWORD_PER_DAY = RatePolicy("forgot-day", "20/day", algorithm="moving", shared=True)
# Any IP; going over it is not reported.
FORGOT_PASSWORD_PER_EMAIL = RatePolicy("forgot-email", "5/hour", algorithm="moving", shared=True)
RESET_PASSWORD = RatePolicy("reset", "10/minute", algorithm="moving", auto_block=True, shared=True)
# Each try checks a password, and each success sends an email.
GOOGLE_LINK = RatePolicy(
    "google-link", "10/hour", key=Key.principal, algorithm="moving", shared=True
)
REFRESH = RatePolicy("refresh", "30/minute")

BOOKING_CREATE = RatePolicy("booking", "10/minute", key=Key.principal, shared=True)
# Each may ask the payment company for a page.
PAYMENT_START = RatePolicy("payment_start", "10/minute", key=Key.principal, shared=True)
# The page asks every few seconds while it waits for the result.
PAYMENT_CHECK = RatePolicy("payment_check", "10/minute", key=Key.principal, shared=True)
# Works out every date of a tour and holds the tour meanwhile.
PRICE_SUGGESTIONS = RatePolicy("price_suggestions", "30/minute", key=Key.principal)
# Each one emails a traveler.
PROVIDER_CANCEL = RatePolicy("provider_cancel", "10/minute", key=Key.principal, shared=True)
# Each try checks a password, and each change sends an email that no other cap holds back.
PAYOUT_DETAILS = RatePolicy(
    "payout-details", "10/day", key=Key.principal, algorithm="moving", shared=True
)
PROBLEM_REPORT = RatePolicy(
    "problem_report", "5/hour", key=Key.principal, shared=True
)  # each asks an admin
IMAGE_UPLOAD = RatePolicy("upload", "20/minute", key=Key.principal)
ANNOUNCEMENT = RatePolicy("announcement", "10/hour", key=Key.principal, shared=True)
TICK = RatePolicy(
    "tick", "6/minute", key=Key.global_, shared=True
)  # the scheduled jobs, everyone together
# Generous: a household or an office can share one address.
SEARCH = RatePolicy("search", "120/minute")
# New sentences that may use the AI (docs/search). Over it nobody is refused: the search goes on
# without the AI. The limit per day keeps one address from using up everyone's daily allowance.
SMART_SEARCH = RatePolicy("smart_search", "10/minute;100/day", shared=True)
