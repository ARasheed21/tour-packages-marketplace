# Practical API Development Playbook

## Purpose

Use this playbook to plan, specify, build, test, secure, deploy, operate, and retire APIs. It is written for product managers, architects, developers, QA engineers, security teams, and AI agents that create or review PRDs.

The playbook is organized into phases. Each phase has:

- a goal,
- concise execution steps,
- required deliverables,
- exit criteria,
- instructions for AI agents.

The phases are sequential for governance, but implementation teams may run compatible activities in parallel after the contract and security boundaries are clear.

---

## A. Working rules for AI agents

An AI agent working on an API PRD should follow these rules before writing code or a solution:

1. Identify the business outcome before proposing endpoints.
2. Ask for missing information only when it changes architecture, security, compliance, cost, or acceptance criteria.
3. State assumptions explicitly in the PRD.
4. Separate functional requirements from non-functional requirements.
5. Treat the API contract as a shared product contract, not an implementation detail.
6. Prefer the simplest architecture that meets the stated scale and reliability needs.
7. Never invent compliance obligations, service limits, credentials, or external integrations.
8. Design authorization at the object and field level where data is sensitive.
9. Include failure behavior, retries, idempotency, observability, and rollback from the beginning.
10. Produce testable acceptance criteria for every important requirement.
11. Mark decisions that require human approval: payment, privacy, medical data, destructive actions, production changes, and irreversible migrations.
12. Reuse existing platform standards for authentication, errors, logging, pagination, and versioning.

### AI agent operating loop

```text
Read context
  -> extract goals and constraints
  -> identify unknowns and assumptions
  -> propose architecture options
  -> choose with stated trade-offs
  -> write contract and PRD
  -> generate tests and implementation tasks
  -> review security and operations
  -> produce handoff package
```

### Minimum discovery questions

Before designing the API, answer:

- Who are the consumers: browser, mobile, internal service, partner, public developer, or AI agent?
- What business capability does the API expose?
- Which users, tenants, or systems own the data?
- What actions are reads, writes, long-running jobs, or events?
- What data is sensitive or regulated?
- What traffic, payload size, concurrency, and growth are expected?
- What latency, availability, durability, and recovery targets apply?
- What existing systems, APIs, schemas, and identity providers must be integrated?
- Which changes are backward-compatible and which may break clients?
- Who owns the service and who approves security, data, and production decisions?

---

## B. Phase 0 — Intake and project framing

### Goal

Turn an informal request into a bounded API initiative with a known owner, business outcome, and decision scope.

### Steps

1. Name the product, capability, and primary users.
2. Write the problem in one paragraph.
3. Define the desired business outcome and measurable success indicators.
4. List in-scope and out-of-scope capabilities.
5. Identify stakeholders, approvers, dependencies, and deadlines.
6. Record assumptions and unresolved questions.
7. Decide whether the deliverable is a new API, an extension, a migration, or a retirement.

### Deliverables

- Project brief.
- Stakeholder and ownership map.
- Scope and non-scope list.
- Success metrics.
- Assumption and risk register.
- Initial decision log.

### Exit criteria

- A business owner and technical owner are named.
- The problem and expected outcome are understandable without implementation knowledge.
- Scope boundaries are agreed.
- High-impact unknowns have owners and due dates.

### AI agent output format

```text
Problem:
Business outcome:
Primary consumers:
In scope:
Out of scope:
Success metrics:
Constraints:
Known risks:
Open questions:
Approvers:
```

---

## C. Phase 1 — Domain and data discovery

### Goal

Understand the business objects, actions, ownership, lifecycle, and data sensitivity before defining endpoints.

### Steps

1. Identify business nouns: users, orders, invoices, devices, messages, records, or other resources.
2. Identify business actions: create, approve, reserve, cancel, export, reconcile, or notify.
3. Define each resource’s lifecycle and allowed transitions.
4. Identify the source of truth for each field.
5. Map relationships and ownership boundaries.
6. Classify data as public, internal, confidential, personal, financial, health, credential, or regulated.
7. Record retention, deletion, residency, and audit requirements.
8. Identify duplicate, inconsistent, or legacy data.

### Deliverables

- Domain glossary.
- Entity and relationship model.
- Resource lifecycle/state diagram.
- Data classification matrix.
- Data ownership and source-of-truth map.
- Retention and deletion requirements.
- Integration inventory.

### Exit criteria

- Every public resource has an owner.
- Sensitive fields are identified.
- State transitions and invalid transitions are defined.
- No API response is designed before sensitive fields have an exposure decision.

### Required data classification table

| Field | Classification | Owner | Allowed readers | Storage | Retention | Audit required |
|---|---|---|---|---|---|---|
| `id` | Internal | Service A | Authorized clients | Database | Product policy | Usually |
| `email` | Personal | Account service | User and support roles | Encrypted database | Policy | Yes for changes |
| `secret` | Credential | Security platform | Never returned | Secret manager | Rotation policy | Access events |

---

## D. Phase 2 — Requirements and PRD

### Goal

Convert discovery into a decision-ready PRD that a team can implement and verify.

### PRD structure

#### 1. Summary

State what the API enables and why it matters.

#### 2. Users and use cases

Describe each consumer and the task they need to complete.

#### 3. Functional requirements

For each capability, define:

- trigger,
- actor,
- preconditions,
- request,
- business rules,
- response,
- side effects,
- failure behavior,
- audit requirements.

#### 4. Non-functional requirements

Specify measurable targets for:

- latency, including percentile targets,
- throughput and concurrency,
- availability and uptime,
- data durability,
- recovery time objective (RTO),
- recovery point objective (RPO),
- security,
- privacy and compliance,
- scalability,
- accessibility where relevant,
- cost and operational limits.

#### 5. API scope

List resources, operations, events, integrations, and exclusions.

#### 6. Data requirements

Include schemas, validation, data ownership, retention, privacy, and migration needs.

#### 7. Authorization model

Define actors, roles, scopes, tenant boundaries, object ownership, field restrictions, and audit events.

#### 8. Operational requirements

Define logs, metrics, traces, dashboards, alerts, runbooks, support ownership, and incident severity.

#### 9. Delivery plan

Include milestones, dependencies, test environments, rollout method, rollback, and deprecation.

#### 10. Acceptance criteria

Use objective statements that can be tested.

### Good acceptance criterion

```text
Given an authenticated user with orders:read scope
When the user requests an order they own
Then the API returns 200 with the documented order schema
And excludes payment credentials
And records a read audit event
```

### Weak acceptance criterion

```text
The API should be secure and fast.
```

### PRD quality gate

The PRD is ready when another engineer can identify what to build, a QA engineer can test it, a security reviewer can assess it, and an operator can run it without guessing the intended behavior.

---

## E. Phase 3 — Architecture and API style decision

### Goal

Choose an architecture and interface style that fit the consumers, data, scale, team, and change pattern.

### Decision steps

1. Decide between REST, GraphQL, gRPC, events, WebSockets, or a combination.
2. Decide whether the capability belongs in a monolith, modular monolith, or microservice.
3. Identify synchronous and asynchronous operations.
4. Choose the system of record and data ownership boundary.
5. Decide whether a gateway, service mesh, or reverse proxy is required.
6. Identify caching, queue, and search needs.
7. Estimate capacity and dependency behavior.
8. Record rejected alternatives and reasons.

### Interface selection

| Need | Preferred starting point |
|---|---|
| Public resource API | REST with OpenAPI |
| Flexible connected data for rich clients | GraphQL with cost controls |
| Low-latency internal service calls | gRPC or REST, based on team standards |
| Long-running work | Asynchronous job API plus queue |
| Server-to-client real-time updates | WebSockets or managed push service |
| Durable integration between services | Events through a broker |

Do not choose GraphQL solely to avoid designing resources. Do not choose microservices solely because the system is expected to grow. The architecture must solve a stated problem.

### Architecture deliverables

- Context diagram.
- Container or service diagram.
- Request and event flow diagrams.
- Architecture Decision Records (ADRs).
- Capacity estimate.
- Dependency and failure map.
- Security boundary diagram.
- Data ownership decision.

### Exit criteria

- Every component has a responsibility and owner.
- Synchronous and asynchronous paths are explicit.
- External dependencies have timeout and failure behavior.
- The chosen design satisfies the PRD targets.
- Alternatives and trade-offs are recorded.

---

## F. Phase 4 — Contract and schema design

### Goal

Define the API contract before implementation so producers, consumers, QA, security, and documentation use the same source of truth.

### REST contract steps

1. Name resources with nouns.
2. Assign HTTP methods and status codes.
3. Define path parameters, query parameters, headers, and body schemas.
4. Define success and error responses.
5. Define pagination, filtering, sorting, and field selection.
6. Define idempotency for create or retryable operations.
7. Define concurrency behavior with ETags or version fields where needed.
8. Define authentication and authorization requirements per operation.
9. Define examples for normal, boundary, and failure cases.
10. Publish the OpenAPI document.

### REST conventions

```text
GET    /api/v1/orders/{order_id}
POST   /api/v1/orders
PATCH  /api/v1/orders/{order_id}
DELETE /api/v1/orders/{order_id}
GET    /api/v1/orders?status=paid&limit=20&cursor=...
```

Use `201 Created` for successful creation, `202 Accepted` for asynchronous work, `204 No Content` where no body is needed, `400` or `422` for invalid input, `401` for missing authentication, `403` for insufficient permission, `404` for missing resources, `409` for conflicts, and `429` for rate limits.

### GraphQL contract steps

1. Define domain types and nullability.
2. Define queries, mutations, and subscriptions.
3. Define pagination and maximum page sizes.
4. Define field-level authorization.
5. Define query complexity and depth rules.
6. Define errors, partial data, and operation names.
7. Define deprecation directives and schema evolution rules.
8. Publish schema documentation and examples.

### Event contract steps

1. Name events in past tense, such as `OrderPlaced`.
2. Define event ID, type, version, timestamp, producer, subject, and correlation ID.
3. Define payload schema and compatibility rules.
4. Define delivery, retry, ordering, and duplicate behavior.
5. Define dead-letter handling and replay policy.
6. Define privacy and retention requirements.

### Standard error envelope

```json
{
  "error": {
    "code": "RESOURCE_CONFLICT",
    "message": "The order cannot be updated in its current state.",
    "details": [
      {"field": "status", "reason": "already_cancelled"}
    ],
    "request_id": "req_abc123"
  }
}
```

### Contract deliverables

- OpenAPI file for REST.
- GraphQL SDL for GraphQL.
- AsyncAPI or event-schema document for events.
- Example requests and responses.
- Error catalog.
- Pagination and filtering standard.
- Authentication and authorization matrix.
- Compatibility policy.

### Exit criteria

- Contract review is complete.
- Schemas validate.
- All operations have success and failure responses.
- Sensitive fields are intentionally included or excluded.
- Consumers can generate clients or tests from the contract.

---

## G. Phase 5 — Identity, authorization, and threat model

### Goal

Make access control explicit before implementation and identify how the design can be abused.

### Authentication steps

1. Choose the identity provider or approved authentication mechanism.
2. Prefer OAuth 2.0/OIDC and short-lived JWT access tokens for modern user and partner access.
3. Use API keys only for controlled machine identification, with rotation and limits.
4. Validate issuer, audience, signature, expiration, token type, and scopes.
5. Define refresh, revocation, rotation, and incident procedures.
6. Keep secrets in a vault and never in source code or URLs.

### Authorization steps

1. Define actors and roles.
2. Define OAuth scopes per capability.
3. Define tenant and organization boundaries.
4. Define object ownership checks.
5. Define field-level restrictions for sensitive data.
6. Define administrative and break-glass access.
7. Define audit events for access and changes.
8. Test both allowed and denied paths.

### Threat-model steps

For each endpoint or operation, ask:

- Can an attacker change an object ID and access another user’s record?
- Can a normal user call an administrative function?
- Can a client set fields it should only read?
- Can an attacker submit an expensive query or oversized payload?
- Can input reach SQL, shell, template, or URL execution?
- Can a service call an internal destination through user-controlled input?
- Can old, forgotten, or debug endpoints be discovered?
- Can logs or errors reveal secrets or personal data?

### Security deliverables

- Authentication decision.
- Authorization matrix.
- Data classification and field exposure review.
- Threat model and abuse cases.
- Security control mapping.
- Secrets and key-management plan.
- Audit-event catalog.
- Security test plan.

### Exit criteria

No endpoint is marked ready until its actor, scope, object access, field exposure, audit event, and failure response are defined.

---

## H. Phase 6 — Data, persistence, and integration design

### Goal

Define how data is stored, transformed, synchronized, and deleted without leaking internal models into the public contract.

### Steps

1. Assign one owner and source of truth for each business field.
2. Choose storage based on consistency, query, volume, and lifecycle needs.
3. Separate public DTOs from database entities.
4. Define normalization or read-model denormalization intentionally.
5. Define migrations and backward-compatible schema changes.
6. Define transactions and isolation boundaries.
7. Define cache keys, TTL, invalidation, and privacy rules.
8. Define external data mappings and transformation errors.
9. Define retention, deletion, export, and archival.
10. Define backup, restore, RPO, and RTO.

### Microservice data rules

- A service owns its database or data boundary.
- Other services use APIs or events instead of shared-table writes.
- Distributed workflows use Sagas or explicit state machines.
- Consumers are idempotent.
- Eventual consistency is visible in product behavior and documentation.

### Deliverables

- Logical data model.
- Physical schema or collection design.
- Data ownership map.
- Migration plan.
- Cache design.
- Integration mapping.
- Backup and recovery plan.
- Data lifecycle policy.

### Exit criteria

- The public API does not expose accidental internal fields.
- Data writes have ownership and transaction rules.
- Cache consistency is defined.
- Migrations work with old and new application versions during rollout.

---

## I. Phase 7 — Implementation planning and repository setup

### Goal

Break the contract into small, reviewable engineering tasks with a repeatable project structure.

### Recommended repository structure

```text
project/
├── docs/
│   ├── prd.md
│   ├── openapi.yaml
│   ├── adr/
│   └── runbooks/
├── src/
│   ├── api/
│   ├── domain/
│   ├── services/
│   ├── repositories/
│   ├── schemas/
│   ├── security/
│   └── observability/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   ├── security/
│   └── load/
├── infra/
├── scripts/
├── Dockerfile
└── README.md
```

### Task breakdown

Create tasks in this order:

1. Project bootstrap and configuration.
2. Contract and schema files.
3. Authentication and authorization middleware.
4. Domain models and business rules.
5. Persistence and migrations.
6. Endpoint or resolver implementation.
7. Validation and error handling.
8. Events, jobs, or WebSockets.
9. Cache and performance controls.
10. Observability.
11. Tests.
12. Documentation and deployment.

Each task should include its files, dependencies, acceptance criteria, test cases, and rollback impact.

### AI-generated implementation task format

```text
Task: Add POST /api/v1/orders
Owner: Orders service
Depends on: order schema, authentication middleware, database migration
Files: src/api/orders.py, src/schemas/order.py, tests/...
Behavior: create a pending order and emit OrderPlaced after commit
Errors: 401, 403, 409, 422
Security: orders:write plus tenant and user ownership checks
Observability: request ID, audit event, latency metric
Acceptance criteria: ...
```

---

## J. Phase 8 — Build the API safely

### Goal

Implement the contract while preserving security, testability, and separation of concerns.

### Build steps

1. Implement configuration and environment validation.
2. Implement request authentication and authorization dependencies.
3. Implement schemas and server-side validation.
4. Implement domain services and business rules.
5. Implement repositories and parameterized queries.
6. Implement endpoints, resolvers, or consumers.
7. Add transformation between persistence models and public DTOs.
8. Add uniform error handling.
9. Add idempotency for retryable writes.
10. Add timeouts, retry policies, and circuit breakers for dependencies.
11. Add structured logs, metrics, traces, and audit events.
12. Generate or update API documentation.

### Implementation rules

- Keep controllers, handlers, and resolvers thin.
- Keep business logic in testable services.
- Do not trust client-supplied ownership or role fields.
- Do not return database entities directly.
- Do not log raw requests by default.
- Do not retry non-idempotent operations without an idempotency strategy.
- Do not add a new API version for a non-breaking change.
- Do not put secrets in code or container images.

### Exit criteria

- Implementation matches the contract.
- All required security and error paths exist.
- No known sensitive field leaks.
- Tests and documentation are updated with the implementation.

---

## K. Phase 9 — Performance and resilience

### Goal

Make the API predictable under expected load and controlled under failure.

### Steps

1. Establish baseline latency, throughput, error rate, and resource use.
2. Add indexes and optimize known slow queries.
3. Add pagination and maximum result sizes.
4. Add cache-aside or another selected caching strategy.
5. Set cache TTL and invalidation behavior.
6. Add rate limiting and throttling by client or token.
7. Set request, connection, queue, and dependency timeouts.
8. Add bounded retries with exponential backoff and jitter.
9. Add circuit breakers and bulkheads.
10. Define degraded behavior when dependencies are unavailable.
11. Test peak and failure conditions.

### GraphQL-specific controls

- depth limit,
- query complexity budget,
- persisted queries,
- DataLoader batching,
- cursor pagination,
- maximum page size,
- resolver timeouts,
- field-level caching,
- operation allow-listing for sensitive clients.

### Resilience deliverables

- Capacity model.
- Load-test plan and results.
- Rate-limit policy.
- Cache design and invalidation plan.
- Dependency timeout/retry matrix.
- Circuit-breaker and fallback policy.
- SLO and error-budget definition.

### Exit criteria

- The system meets agreed targets at expected load.
- Failure tests produce controlled outcomes.
- No retry or cache policy can create an uncontrolled amplification loop.

---

## L. Phase 10 — Testing and quality gates

### Goal

Prove correctness, compatibility, security, capacity, and recoverability before release.

### Test plan

| Test type | Purpose | Minimum coverage |
|---|---|---|
| Unit | Verify local logic | Validation, transformation, policies, state transitions |
| Integration | Verify dependencies | Database, cache, broker, identity provider |
| Contract | Verify client/provider agreement | Schemas, status codes, required fields |
| End-to-end | Verify user journeys | Critical business flows |
| Security | Verify abuse resistance | BOLA, injection, auth bypass, secrets, TLS |
| Load | Verify expected capacity | Peak concurrency and throughput |
| Stress | Find failure limits | Beyond expected capacity |
| Recovery | Verify restoration | Backup, rollback, queue replay, failover |

### Test-case template

```text
ID: SEC-ORDER-004
Scenario: User requests another tenant's order
Given: valid token with orders:read scope
When: GET /api/v1/orders/{foreign_order_id}
Then: return 403 or an approved not-found response
And: do not reveal whether the object exists
And: emit a security audit event
```

### AI test-generation instructions

Ask the agent to generate cases for:

- happy path,
- missing fields,
- wrong types,
- boundary values,
- duplicate requests,
- expired and malformed credentials,
- unauthorized objects,
- forbidden fields,
- dependency timeout,
- dependency error,
- duplicate messages,
- stale cache,
- rate-limit exhaustion,
- partial GraphQL data,
- migration compatibility,
- rollback behavior.

### Exit criteria

- All critical tests pass.
- Contract tests pass for supported clients.
- Security findings are resolved or approved with owners and deadlines.
- Load and recovery results meet the PRD targets.

---

## M. Phase 11 — Documentation and developer experience

### Goal

Make the API usable without direct assistance from the implementation team.

### Documentation set

1. API overview and use cases.
2. Authentication setup.
3. Quick-start example.
4. OpenAPI or GraphQL schema.
5. Endpoint and field reference.
6. Request and response examples.
7. Error catalog.
8. Pagination, filtering, and sorting guide.
9. Webhooks, events, or WebSocket guide.
10. Rate limits and quotas.
11. Versioning and deprecation policy.
12. Security and data-handling rules.
13. Changelog and migration guides.
14. Status page and support path.
15. Runbooks for operators.

### Documentation quality gate

A new developer should be able to obtain credentials in a sandbox, make a successful request, understand an error, find a limit, and migrate between supported versions using only the published documentation.

---

## N. Phase 12 — CI/CD, deployment, and release

### Goal

Deliver changes repeatedly with controlled risk and a known rollback path.

### Pipeline stages

```text
Lint and format
  -> Unit tests
  -> Contract and integration tests
  -> Security and secret scans
  -> Build artifact/container
  -> Dependency and image scan
  -> Deploy staging
  -> Smoke tests
  -> Load or targeted regression tests
  -> Canary or blue-green release
  -> Observe SLOs
  -> Promote or rollback
```

### Deployment requirements

- Immutable, versioned artifacts.
- Environment-specific configuration outside the image.
- Secrets injected through a managed secret system.
- Health and readiness checks.
- Database migrations that support rolling deployment.
- Feature flags for risky behavior.
- Automatic or one-command rollback.
- Post-deployment verification.

### Release checklist

- [ ] Contract changes reviewed.
- [ ] Breaking-change assessment completed.
- [ ] Migration tested with old and new application versions.
- [ ] Security and dependency scans passed.
- [ ] Monitoring dashboards and alerts updated.
- [ ] Runbook and rollback steps verified.
- [ ] Changelog and release notes published.
- [ ] Owner is available during rollout.

---

## O. Phase 13 — Operations, monitoring, and incident response

### Goal

Detect, diagnose, and recover from failures before they become prolonged user impact.

### Instrumentation

Every request should carry a correlation ID. Distributed traces should connect gateway, service, database, queue, and external dependency spans.

Collect:

- request count,
- latency percentiles,
- response codes,
- error rate,
- saturation,
- CPU and memory,
- event-loop lag where relevant,
- queue depth and age,
- cache hit rate,
- authentication failures,
- authorization denials,
- rate-limit rejections,
- GraphQL query cost and resolver timing,
- deployment version.

### Alert design

An alert should identify:

- what changed,
- why it matters,
- affected service or users,
- severity,
- owner,
- runbook,
- escalation path,
- safe immediate action.

Avoid alerts for every isolated error. Alert on sustained SLO risk, rapid failure trends, security anomalies, queue accumulation, or resource exhaustion.

### Incident workflow

1. Detect and acknowledge.
2. Assess severity and affected scope.
3. Stabilize: rate limit, disable a feature, fail over, or roll back.
4. Communicate status and ownership.
5. Restore service.
6. Preserve evidence and audit data.
7. Identify root and contributing causes.
8. Produce remediation tasks.
9. Review the incident without blame.
10. Rehearse the updated procedure.

### Recovery requirements

Define RTO and RPO per data class. Test backups, restore procedures, queue replay, credential revocation, failover, and rollback. A recovery plan that has never been tested is only a hypothesis.

---

## P. Phase 14 — Versioning, change management, and retirement

### Goal

Evolve the API without surprising or breaking consumers.

### Change classification

| Change | Usually compatible? | Action |
|---|---:|---|
| Add optional response field | Yes | Document and monitor |
| Add optional request field | Usually | Validate defaults and document |
| Add new endpoint | Yes | Publish contract |
| Change field meaning | No | New version or migration |
| Remove field | No | Deprecate, measure use, then sunset |
| Change type or requiredness | No | New version or coordinated migration |
| Change authorization | Potentially | Security review and client notice |

### Retirement process

1. Announce deprecation and replacement.
2. Publish migration guide and deadline.
3. Add deprecation headers or warnings where supported.
4. Measure remaining consumers.
5. Contact high-impact consumers.
6. Freeze new features on the old version.
7. Apply sunset after the published period.
8. Monitor error and support impact after removal.

---

## Q. Phase 15 — Governance and final handoff

### Goal

Transfer the API into steady ownership with enough evidence to operate it safely.

### Final handoff package

- Approved PRD.
- Architecture diagram and ADRs.
- OpenAPI, GraphQL, or event contract.
- Data model and migration scripts.
- Authorization matrix.
- Threat model and security test results.
- Test plan and results.
- Deployment pipeline.
- Dashboards and alert definitions.
- Runbooks and incident contacts.
- Backup and recovery evidence.
- Changelog and version policy.
- Ownership and support schedule.
- Cost and capacity assumptions.

### Definition of done

An API is ready for production when:

- its contract is approved and versioned,
- requirements map to tests,
- authentication and object-level authorization work,
- validation and safe errors are consistent,
- sensitive data is protected,
- limits and resilience controls are active,
- migrations and rollback are tested,
- documentation is published,
- dashboards and alerts exist,
- support ownership is assigned,
- recovery has been tested,
- known risks have owners and due dates.

---

## R. Reusable PRD template

```markdown
# [API or capability name]

## 1. Summary
[What the API does and why it exists]

## 2. Problem and outcome
- Problem:
- Business outcome:
- Success metrics:

## 3. Users and consumers
- Consumer:
- User roles:
- Tenant or organization model:

## 4. Scope
### In scope
### Out of scope

## 5. Use cases
1. [Actor] needs to [action] because [reason].

## 6. Functional requirements
| ID | Requirement | Priority | Acceptance criteria |
|---|---|---|---|
| FR-001 | | Must | |

## 7. API contract
- Style: REST / GraphQL / gRPC / events / hybrid
- Base URL or endpoint:
- Resources or operations:
- Request schemas:
- Response schemas:
- Errors:
- Pagination:
- Idempotency:
- Events/webhooks:

## 8. Security and privacy
- Authentication:
- Roles and scopes:
- Object and field authorization:
- Data classification:
- Encryption:
- Audit events:
- Retention/deletion:
- Threats and controls:

## 9. Non-functional requirements
- Latency:
- Throughput:
- Availability:
- RTO/RPO:
- Payload/query limits:
- Rate limits:
- Scalability:
- Cost:

## 10. Data and integrations
- Source of truth:
- Storage:
- Migrations:
- External dependencies:
- Timeout/retry behavior:
- Cache behavior:

## 11. Observability
- Logs:
- Metrics:
- Traces:
- Dashboards:
- Alerts:
- Runbooks:

## 12. Testing
- Unit:
- Integration:
- Contract:
- Security:
- Load:
- Recovery:

## 13. Delivery
- Milestones:
- Environments:
- CI/CD:
- Rollout:
- Rollback:
- Feature flags:

## 14. Versioning and lifecycle
- Version strategy:
- Compatibility rules:
- Deprecation:
- Sunset:

## 15. Risks and decisions
| Risk or decision | Impact | Mitigation or decision | Owner |
|---|---|---|---|

## 16. Approval
- Product:
- Engineering:
- Security:
- Data/privacy:
- Operations:
```

---

## S. Reusable AI-agent prompt for API PRDs

```text
You are an API product architect.

Read the supplied business context, existing contracts, repository conventions, and security requirements. Create an implementation-ready API PRD.

Rules:
1. Start with the business problem and measurable outcome.
2. Separate assumptions, confirmed facts, and open questions.
3. Define consumers, actors, resources, states, and ownership.
4. Choose REST, GraphQL, events, WebSockets, or a hybrid only after explaining the need.
5. Define request, response, error, pagination, idempotency, and versioning behavior.
6. Include authentication, scopes, roles, tenant isolation, object-level and field-level authorization.
7. Include validation, privacy, encryption, retention, audit events, and threat controls.
8. Include latency, throughput, availability, RTO, RPO, rate, payload, and query limits.
9. Include dependency timeouts, retries, circuit breakers, caching, and degraded behavior.
10. Generate acceptance criteria for every functional and non-functional requirement.
11. Generate unit, integration, contract, security, load, and recovery test cases.
12. Include observability, dashboards, alerts, runbooks, deployment, rollback, and ownership.
13. Identify breaking changes and define a migration and deprecation plan.
14. Do not invent credentials, legal conclusions, external facts, or unsupported integrations.
15. End with a decision log, risk register, deliverables list, and unresolved questions.

Output sections:
- Executive decision
- Assumptions and open questions
- Problem and goals
- Users and use cases
- Scope
- Domain and data model
- Architecture decision
- API contract
- Security and privacy
- Non-functional requirements
- Failure and resilience behavior
- Observability
- Testing strategy
- Delivery plan
- Versioning and lifecycle
- Acceptance criteria
- Risks and decisions
- Handoff checklist
```

---

## T. Quick reference: A-to-Z deliverables

| Letter | Phase | Primary deliverable |
|---|---|---|
| A | API intake | Project brief and ownership |
| B | Business discovery | Use cases and outcome metrics |
| C | Contract design | OpenAPI, GraphQL SDL, or event schema |
| D | Data design | Data model and ownership map |
| E | Endpoint planning | Resource and operation catalog |
| F | Failure planning | Error and dependency behavior |
| G | Governance | Standards, ADRs, and decision log |
| H | Human access | Authentication and authorization matrix |
| I | Integration | Mapping, events, webhooks, and dependencies |
| J | Jobs | Async workflows, queues, and idempotency |
| K | Key management | Secrets, rotation, and encryption plan |
| L | Limits | Rate, payload, query, and concurrency controls |
| M | Monitoring | Logs, metrics, traces, dashboards, alerts |
| N | Non-functional requirements | SLO, RTO, RPO, capacity, and cost targets |
| O | Operations | Runbooks, support, and incident response |
| P | PRD | Approved implementation-ready requirements |
| Q | Quality | Test strategy and results |
| R | Release | CI/CD, rollout, and rollback plan |
| S | Security | Threat model and control evidence |
| T | Transformation | DTO and integration mapping rules |
| U | Usability | Developer documentation and sandbox |
| V | Versioning | Compatibility, deprecation, and sunset plan |
| W | Webhooks/WebSockets | Real-time contract and reconnect rules |
| X | eXceptions | Error catalog and safe responses |
| Y | Year-two operations | Capacity, cost, and maintenance plan |
| Z | Zero-surprise handoff | Final acceptance and ownership transfer |

---

## U. Final decision checklist for an AI agent

Before finalizing any API PRD or implementation plan, verify:

- [ ] The business outcome is measurable.
- [ ] Consumers and ownership are known.
- [ ] Resources, operations, state transitions, and side effects are defined.
- [ ] The interface style matches the actual use case.
- [ ] Request, response, error, pagination, and idempotency contracts exist.
- [ ] Authentication and authorization are explicit.
- [ ] Sensitive data and compliance controls are identified.
- [ ] Object-level and field-level access are tested.
- [ ] Limits, caching, timeouts, retries, and failure behavior are defined.
- [ ] Synchronous and asynchronous flows are separated.
- [ ] Logs, metrics, traces, dashboards, and alerts are specified.
- [ ] Contract, security, load, and recovery tests are included.
- [ ] CI/CD, rollout, rollback, and migration are described.
- [ ] Versioning, deprecation, and sunset rules are included.
- [ ] Documentation and developer onboarding are deliverables.
- [ ] Risks, assumptions, open questions, and human approvals are visible.
- [ ] Every important requirement has an objective acceptance criterion.

This checklist is the minimum standard for an API that an AI agent can hand to a delivery team without hiding important engineering, security, or operational decisions.
