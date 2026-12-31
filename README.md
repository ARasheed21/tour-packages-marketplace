# Tour Packages Marketplace

A marketplace where approved tour providers publish tour packages, travelers send booking requests, and admins moderate the platform.

Monorepo:

- `backend/`: FastAPI + PostgreSQL API. See [backend/README.md](backend/README.md) for setup.
- `frontend/`: React website. See [frontend/README.md](frontend/README.md) for setup, and the [design system](docs/frontend/design-system.md)
- `docs/`: product spec, design docs, ADRs, runbooks

Current design: [docs/superpowers/specs/2026-12-11-backend-mvp-design.md](docs/superpowers/specs/2026-12-11-backend-mvp-design.md)

API contract: [docs/openapi.json](docs/openapi.json), with the [error codes](docs/error-catalog.md) and [who may call what](docs/authorization-matrix.md)

Deploying and operating: [API](docs/runbooks/deploy.md), [website](docs/runbooks/website.md), [releases](docs/runbooks/release.md), [staging](docs/runbooks/staging.md), [backups](docs/runbooks/backups.md), [load tests](docs/runbooks/load-tests.md), [failure tests](docs/runbooks/failure-tests.md)

Security: [docs/threat-model.md](docs/threat-model.md)

Architecture decisions: [docs/adr](docs/adr/README.md)
