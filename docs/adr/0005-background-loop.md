# 5. Background work inside the API process

**Decision.** Booking requests that nobody answered within 48 hours are closed by a small loop inside the API
process, every five minutes. The time limit is a platform setting. `BOOKING_EXPIRY_INTERVAL_SECONDS=0`
turns the loop off.

**Why.** Free hosting has one process and no job queue. The loop uses the same locks as everyone else, so
several copies at once, or a provider answering at the same moment, are safe.

**Consequences.** Nothing is closed while the server sleeps. It catches up after the next start. If there is
ever more background work, move it to a worker and set the interval to 0 here.
