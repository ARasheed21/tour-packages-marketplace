# Architecture decisions

One short page per decision that would be expensive to change. The full design is in the
[spec](../superpowers/specs/2026-12-11-backend-mvp-design.md).

1. [A modular monolith with layers](0001-modular-monolith.md)
2. [Row locks for places and statuses](0002-row-locks.md)
3. [Short access tokens and rotating refresh cookies](0003-tokens.md)
4. [Keyset pagination](0004-keyset-pagination.md)
5. [Background work inside the API process](0005-background-loop.md)
6. [The contract and the access rules are generated and tested](0006-generated-contract.md)
7. [The website and the API share one address](0007-frontend-same-origin.md)
8. [A transactional outbox and an in-process worker for notifications](0008-outbox-and-notifications.md)
9. [Tour times: a local start and a zone as the truth, UTC instants derived](0009-booking-time-model.md)
10. [An API gateway in two layers: a package inside the app and the website's edge](0010-api-gateway.md)
11. [Our own analytics: anonymous events and daily totals in Postgres](0011-analytics.md)
12. [Cancellation policies: tiered rules, copied onto each booking](0012-cancellation-policies.md)
13. [Payments: after the provider accepts, in Egyptian pounds, on Paymob's page](0013-payments.md)
14. [Prices: a live edit, an own price per date, and a saved "from" price](0014-prices.md)
15. [Price suggestions: written rules in a package of our own, and the provider decides](0015-price-suggestions.md)
16. [Tour features: a list in the code, and three answers per tour](0016-tour-features.md)
17. [The search core: words and meaning in Postgres, with an AI it can do without](0017-search-core.md)
18. [Observability: OpenTelemetry and Grafana Cloud, without personal data](0018-observability.md)
19. [Load tests in a lab, and a tour that is read with few queries](0019-load-tests.md)
20. [Failure tests: break each dependency on purpose, and check the other side's record](0020-failure-tests.md)
21. [Two copies: share only what must not double, and in Postgres](0021-two-copies.md)
22. [Safe releases: staging first, a button, and a way back that is tested](0022-safe-releases.md)
