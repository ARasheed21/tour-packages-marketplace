# 1. A modular monolith with layers

**Decision.** One FastAPI app and one PostgreSQL database. Each feature is a module with a router (HTTP),
a service (rules and transactions) and a repository (queries).

**Why.** One person can run it, and bookings, tours and providers change together in one
transaction. Separate services would need messages and compensation for the same guarantees.

**Consequences.** Modules call each other's services or repositories directly. If a part ever has to scale
alone, its service is the place to cut.
