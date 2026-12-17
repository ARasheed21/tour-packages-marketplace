# 8. A transactional outbox and an in-process worker for notifications

**Decision.** A change publishes its event into the `event_outbox` table in the same transaction
(`publish()`, never after the commit). A worker inside the API process hands each event to its
subscribers with `FOR UPDATE SKIP LOCKED`, one SAVEPOINT per event: five failures with backoff make an
event `dead`, and an admin can retry it (`GET /admin/events`, `POST /admin/events/{id}/retry`). Any commit
that published wakes the worker at once; when nothing is due within 15 minutes it waits without touching
the database. The marketplace and the notifications module talk only through the versioned events in
`app/contracts`, which imports nothing else from the app. A test enforces this.

**Why.** Calling email code after the commit loses the message if the process dies in between, and ties
the marketplace to email. An outbox row exists if and only if the change committed, and the subscriber's
writes commit together with the "processed" mark, so an event takes effect exactly once. A broker
(Redis, RabbitMQ, QStash) is one more free tier to look after and would still need the outbox. A
separate service is the end state but needs a third deployment and service-to-service auth.

**Consequences.** Nothing new to run or pay for. The worker catches up after the server sleeps, with
a scheduled tick as a backstop that arrives with the notifications module in N2; until then a late
retry of an event runs on the next publishing commit or restart. Events and the error kept on failure hold no personal data in logs,
audit or `last_error` (the class name and SQLSTATE only). There is one consumer, so no per-consumer
progress table: add one with the second consumer. To extract the service later, move
`app/contracts` and the module out, and replace the in-process subscriber with an HTTP relay that POSTs the
same envelope. The envelope id is already the idempotency key.
