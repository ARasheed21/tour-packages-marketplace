# Tour Package Marketplace — MVP Specification

## 1. Product definition

Build a simple tourism marketplace where approved tourism companies, hotels, travel agencies, and other partners publish tour packages. Travelers browse approved tours and submit booking requests. Platform administrators control users, providers, tours, bookings, categories, destinations, reviews, and platform settings.

The MVP has three roles only:

1. **Traveler:** browses tours and manages personal bookings.
2. **Tour provider or partner:** creates and manages their own tour packages and booking requests.
3. **Platform administrator:** manages and moderates the platform.

Tour guides are outside the MVP. The MVP also excludes real payment processing, automated payouts, advanced recommendations, and complex multi-guide operations.

---

## 2. Product goals

The MVP should prove that the platform can:

- publish approved tour packages,
- help travelers discover suitable tours,
- allow travelers to submit booking requests,
- allow providers to manage their tours and booking requests,
- allow administrators to moderate and manage the marketplace,
- protect data through authentication and role-based authorization,
- expose a documented API that a React application can consume.

The API must be built first. The React application must use the published API contract instead of inventing separate frontend behavior.

---

## 3. Roles and permissions

### 3.1 Traveler

Travelers can:

- register and log in,
- update their own profile,
- browse published tours,
- search and filter tours,
- view tour details and available dates,
- submit booking requests,
- view their own bookings,
- cancel eligible bookings,
- review completed bookings.

Travelers cannot:

- create or edit tours,
- see private provider data,
- see another traveler’s bookings,
- approve content,
- manage platform settings.

### 3.2 Tour provider or partner

Providers can:

- apply for a provider account,
- manage their provider profile after approval,
- create draft tours,
- edit their own tours,
- upload tour images,
- submit tours for admin review,
- unpublish their own approved tours,
- view booking requests for their tours,
- accept, reject, or complete eligible bookings.

Providers cannot:

- publish a tour without approval,
- access another provider’s tours or bookings,
- manage categories or destinations globally,
- approve their own provider account,
- access unnecessary traveler data.

### 3.3 Platform administrator

Administrators can:

- view, suspend, and reactivate users,
- approve or reject provider applications,
- review, approve, reject, hide, or archive tours,
- manage categories and destinations,
- view and manage all bookings,
- moderate reviews,
- feature selected tours,
- view audit logs,
- manage basic platform settings.

All administrator actions that change access, content, bookings, or platform configuration should create audit events.

---

## 4. MVP functional requirements

### 4.1 Authentication and profiles

The system must provide:

- traveler registration,
- provider application,
- login and logout,
- access-token refresh,
- password reset design or placeholder flow,
- current-user profile endpoint,
- account status handling,
- role-aware access control.

Use a standard authentication mechanism such as OAuth 2.0/OIDC or short-lived JWT access tokens. Store passwords using a secure password-hashing algorithm. Never store plaintext passwords.

### 4.2 Public tour browsing

Unauthenticated visitors may browse only tours with `published` status.

The marketplace must support:

- tour listing,
- keyword search by title or destination,
- destination filter,
- category filter,
- price range filter,
- duration filter,
- rating sort or filter,
- sorting by newest, price, rating, or popularity,
- pagination,
- tour detail view,
- available-date view,
- review view.

The API must return stable response shapes and pagination metadata.

### 4.3 Tour details

A tour may contain:

- title,
- slug,
- short description,
- full description,
- destination,
- category,
- provider name,
- images,
- duration,
- price per person,
- currency,
- maximum group size,
- meeting point,
- included services,
- excluded services,
- cancellation policy,
- available dates,
- average rating,
- review count.

Provider contact information should be exposed only when the platform policy allows it.

### 4.4 Provider tour workflow

Tour states:

```text
draft
pending_review
published
rejected
unpublished
archived
```

Workflow:

1. Provider creates a draft.
2. Provider completes required details.
3. Provider submits the tour for review.
4. Administrator approves or rejects it.
5. Approved tour becomes visible to travelers.
6. Provider may unpublish an approved tour.
7. Administrator may hide or archive a tour.

A rejected tour should include a safe reason or requested changes for the provider.

### 4.5 Booking workflow

The MVP uses booking requests rather than real-time paid reservations.

A traveler submits:

- tour ID,
- selected tour date,
- number of travelers,
- traveler contact details,
- optional note.

Booking states:

```text
pending
accepted
rejected
cancelled
completed
```

Recommended workflow:

1. Traveler submits a booking request.
2. The API validates date and capacity.
3. The system reserves or temporarily holds the requested capacity according to the selected business rule.
4. Provider accepts or rejects the request.
5. Rejected or cancelled bookings release reserved capacity.
6. Provider marks an accepted booking as completed.
7. Traveler may review a completed booking.

The implementation must make the capacity rule explicit. The recommended MVP rule is to reserve capacity when the request is created and release it if the request is rejected or cancelled.

### 4.6 Reviews

A traveler may create one review only when:

- the booking belongs to that traveler,
- the booking is completed,
- the review has not already been submitted.

Reviews contain:

- rating from 1 to 5,
- optional comment,
- moderation status,
- timestamps.

Administrators may hide or restore reviews.

---

## 5. MVP data model

### User

```text
id
name
email
password_hash
role
status
phone
created_at
updated_at
```

Roles:

```text
traveler
provider
admin
```

### Provider profile

```text
id
user_id
business_name
description
phone
location
logo_url
approval_status
created_at
updated_at
```

Provider approval statuses:

```text
pending
approved
rejected
suspended
```

### Category

```text
id
name
slug
description
status
created_at
updated_at
```

### Destination

```text
id
name
country
slug
description
status
created_at
updated_at
```

### Tour

```text
id
provider_id
category_id
destination_id
title
slug
short_description
description
duration
price_per_person
currency
max_group_size
meeting_point
included_items
excluded_items
cancellation_policy
status
created_at
updated_at
```

### Tour image

```text
id
tour_id
image_url
alt_text
sort_order
created_at
```

### Tour date

Use explicit dates in the MVP instead of recurring availability rules.

```text
id
tour_id
date
capacity
reserved_capacity
available_capacity
status
created_at
updated_at
```

### Booking

```text
id
tour_id
tour_date_id
traveler_id
number_of_travelers
total_price
currency
status
traveler_note
provider_note
created_at
updated_at
```

### Review

```text
id
tour_id
traveler_id
booking_id
rating
comment
status
created_at
updated_at
```

### Audit event

```text
id
actor_id
action
entity_type
entity_id
metadata
ip_address
created_at
```

Audit events should cover provider approvals, tour approvals, booking status changes, account suspensions, review moderation, and administrator edits.

---

## 6. Core API contract

Use `/api/v1` as the initial version prefix.

### Authentication

```text
POST  /api/v1/auth/register
POST  /api/v1/auth/login
POST  /api/v1/auth/refresh
POST  /api/v1/auth/logout
POST  /api/v1/auth/forgot-password
GET   /api/v1/me
PATCH /api/v1/me
```

### Public tours

```text
GET /api/v1/tours
GET /api/v1/tours/{tour_id}
GET /api/v1/tours/{tour_id}/dates
GET /api/v1/tours/{tour_id}/reviews
GET /api/v1/categories
GET /api/v1/destinations
```

Example:

```text
GET /api/v1/tours?destination=dubai&category=adventure&min_price=50&max_price=300&sort=rating&limit=20&cursor=abc
```

### Traveler bookings

```text
GET  /api/v1/me/bookings
POST /api/v1/bookings
GET  /api/v1/bookings/{booking_id}
POST /api/v1/bookings/{booking_id}/cancel
POST /api/v1/bookings/{booking_id}/reviews
```

### Provider tours

```text
GET    /api/v1/provider/profile
PATCH  /api/v1/provider/profile
GET    /api/v1/provider/tours
POST   /api/v1/provider/tours
GET    /api/v1/provider/tours/{tour_id}
PATCH  /api/v1/provider/tours/{tour_id}
DELETE /api/v1/provider/tours/{tour_id}
POST   /api/v1/provider/tours/{tour_id}/submit-review
POST   /api/v1/provider/tours/{tour_id}/unpublish
POST   /api/v1/provider/tours/{tour_id}/dates
PATCH  /api/v1/provider/tour-dates/{tour_date_id}
```

### Provider bookings

```text
GET  /api/v1/provider/bookings
GET  /api/v1/provider/bookings/{booking_id}
POST /api/v1/provider/bookings/{booking_id}/accept
POST /api/v1/provider/bookings/{booking_id}/reject
POST /api/v1/provider/bookings/{booking_id}/complete
```

### Administrator endpoints

```text
GET   /api/v1/admin/users
PATCH /api/v1/admin/users/{user_id}/status

GET   /api/v1/admin/providers
POST  /api/v1/admin/providers/{provider_id}/approve
POST  /api/v1/admin/providers/{provider_id}/reject
POST  /api/v1/admin/providers/{provider_id}/suspend

GET   /api/v1/admin/tours
POST  /api/v1/admin/tours/{tour_id}/approve
POST  /api/v1/admin/tours/{tour_id}/reject
POST  /api/v1/admin/tours/{tour_id}/hide
POST  /api/v1/admin/tours/{tour_id}/archive

GET   /api/v1/admin/bookings
PATCH /api/v1/admin/bookings/{booking_id}

GET   /api/v1/admin/reviews
POST  /api/v1/admin/reviews/{review_id}/hide
POST  /api/v1/admin/reviews/{review_id}/restore

GET   /api/v1/admin/categories
POST  /api/v1/admin/categories
PATCH /api/v1/admin/categories/{category_id}

GET   /api/v1/admin/destinations
POST  /api/v1/admin/destinations
PATCH /api/v1/admin/destinations/{destination_id}

GET /api/v1/admin/audit-events
```

---

## 7. API rules and acceptance requirements

### Authorization

- Public users can read only published tours.
- Travelers can create bookings only for themselves.
- Travelers can read only their own bookings.
- Providers can read and modify only their own tours.
- Providers can read bookings for their own tours only.
- Providers cannot approve their own tours or account.
- Administrators can manage platform-wide resources.
- Authorization is enforced by the backend, not only by React.

### Validation

Validate:

- required tour fields,
- positive prices,
- supported currency,
- valid duration,
- valid category and destination IDs,
- positive group capacity,
- valid date format,
- date not in the past,
- traveler count greater than zero,
- traveler count within available capacity,
- rating between 1 and 5,
- review ownership,
- review eligibility,
- valid state transitions.

### Booking concurrency

The API must safely handle two travelers requesting the final available places at the same time.

The implementation must:

1. validate the requested date,
2. lock or atomically update capacity,
3. verify remaining capacity,
4. create the booking,
5. update reserved capacity in the same transaction where possible,
6. release capacity when the booking is rejected or cancelled.

### Error envelope

All errors should follow one format:

```json
{
  "error": {
    "code": "INSUFFICIENT_CAPACITY",
    "message": "The selected tour date does not have enough capacity.",
    "details": {
      "requested": 4,
      "available": 2
    },
    "request_id": "req_123"
  }
}
```

Use standard HTTP status codes, including `400`, `401`, `403`, `404`, `409`, `422`, `429`, and `500`.

### Pagination

Use cursor pagination for tour, booking, review, and audit lists. Every list response should document:

- items,
- page size,
- next cursor,
- previous cursor where supported,
- total count only if it is affordable and required.

### Security

- Use short-lived access tokens.
- Hash passwords securely.
- Store secrets outside source control.
- Validate and sanitize input.
- Enforce payload size limits.
- Restrict image file type and size.
- Do not expose private traveler data to other travelers or providers.
- Mask private data in logs.
- Record sensitive administrative actions.
- Apply rate limits to authentication and booking endpoints.

---

## 8. React MVP screens

### Public and traveler screens

- Home page.
- Tour listing page.
- Tour details page.
- Login page.
- Registration page.
- Booking form.
- Booking confirmation page.
- Traveler dashboard.
- Booking details page.
- Profile page.

### Provider screens

- Provider application page.
- Provider approval status page.
- Provider dashboard.
- My tours page.
- Create tour page.
- Edit tour page.
- Tour date management.
- Tour submission status.
- Provider bookings page.
- Booking details page.

### Admin screens

- Admin dashboard.
- User management.
- Provider approval queue.
- Tour moderation queue.
- Tour management.
- Booking management.
- Review moderation.
- Categories management.
- Destinations management.
- Audit log viewer.

### React concepts to practice

- React Router.
- Protected routes.
- Role-aware navigation.
- Form validation.
- API loading, empty, and error states.
- Search and filters.
- Pagination.
- Image upload preview.
- Reusable cards, tables, and forms.
- Confirmation dialogs.
- Responsive layouts.
- Optimistic updates as a later improvement.

---

## 9. Post-MVP feature roadmap

### Backend and API additions

#### Booking and payments

- Instant booking confirmation.
- Payment gateway integration.
- Refunds and partial refunds.
- Coupons and promotional prices.
- Provider commissions and payouts.
- Invoices and receipts.
- Tax calculation.
- Payment webhooks.
- Idempotency keys for payment and booking actions.

#### Availability

- Recurring schedules.
- Blackout dates.
- Seasonal pricing.
- Multiple departure times.
- Waitlists.
- Temporary reservation holds.
- Automatic expiration of unpaid bookings.
- Multiple capacity types.

#### Provider tools

- Multiple provider staff accounts.
- Provider roles and permissions.
- Provider analytics.
- Bulk tour import.
- Tour duplication.
- Availability calendar.
- Verification documents.
- Commission and contract management.

#### Traveler features

- Wishlist.
- Saved searches.
- Traveler preferences.
- Personalized recommendations.
- Group bookings.
- Rebooking.
- Review photos.
- Booking-history export.

#### Communication

- Email notifications.
- SMS notifications.
- Push notifications.
- Traveler-provider messaging.
- Automated reminders.
- Cancellation alerts.
- Review reminders.
- Partner webhooks.

#### Platform capabilities

- Full-text search.
- Map-based discovery.
- Recommendation service.
- Fraud detection.
- Dispute management.
- Content moderation workflows.
- Multi-language content.
- Multi-currency pricing.
- Regional tax and policy rules.
- Data warehouse and advanced analytics.

### React additions

- Map-based search.
- Calendar-based availability selection.
- Multi-step checkout.
- Payment interface.
- Wishlist and saved searches.
- Provider analytics charts.
- Drag-and-drop tour editor.
- Rich text editor.
- Advanced image gallery management.
- Real-time booking updates.
- Notification center.
- Admin bulk actions.
- Saved admin filters.
- Internationalization.
- Accessibility improvements.
- Progressive Web App support.
- Error boundaries and retry UI.

### Admin dashboard additions

- Revenue and booking analytics.
- Provider performance reports.
- Cancellation and conversion reports.
- Fraud and risk dashboard.
- Commission configuration.
- Payment and payout management.
- Feature flags.
- Support ticket management.
- System health dashboard.
- API usage analytics.
- Audit export.
- Advanced staff permissions.

---

## 10. Features intentionally excluded from the MVP

Keep these out of the first release:

- Real payment processing.
- Automated provider payouts.
- Commission calculations.
- Tour-guide accounts.
- Multiple guides per tour.
- Dynamic pricing.
- Complex recurring calendars.
- GPS tracking.
- Hotel or flight integrations.
- Recommendation engine.
- Multi-language content management.
- Multi-currency settlement.
- Traveler-provider chat.
- Loyalty points.
- Coupon campaigns.
- Advanced analytics.

Add one post-MVP group at a time after the basic booking flow is reliable.

---

## 11. Delivery phases

### Phase 1 — Foundation

Deliver:

- project brief,
- PRD,
- domain glossary,
- roles and permission matrix,
- data model,
- project setup,
- authentication,
- local Docker environment,
- API documentation setup.

### Phase 2 — Public marketplace

Deliver:

- categories and destinations,
- published-tour listing,
- search and filters,
- pagination,
- tour details,
- public React browsing pages.

### Phase 3 — Provider workflow

Deliver:

- provider application,
- provider approval,
- draft tour creation,
- tour editing,
- image upload,
- tour submission,
- admin moderation,
- provider React dashboard.

### Phase 4 — Booking workflow

Deliver:

- explicit tour dates,
- capacity validation,
- booking creation,
- provider acceptance or rejection,
- traveler dashboard,
- cancellation,
- admin booking management.

### Phase 5 — Trust and quality

Deliver:

- completed-booking reviews,
- audit logs,
- consistent errors,
- contract tests,
- security tests,
- rate limits,
- request logging,
- basic metrics dashboard.

### Phase 6 — React completion

Deliver:

- responsive UI,
- loading, empty, and error states,
- protected routes,
- role-aware navigation,
- form validation,
- end-to-end tests.

### Phase 7 — Post-MVP expansion

Choose one path:

- payments,
- advanced availability,
- notifications,
- provider analytics,
- maps,
- recommendations,
- multi-language support.

---

## 12. Recommended technology options

Choose one backend stack for the first implementation.

### Python

- FastAPI or Django REST Framework.
- PostgreSQL.
- Redis.
- Celery or another task queue.
- OpenAPI.
- Pytest.
- Docker.
- React with TypeScript.

### Node.js

- NestJS, Fastify, or Express.
- PostgreSQL.
- Prisma or another approved ORM.
- Redis.
- BullMQ, RabbitMQ, or another queue.
- OpenAPI.
- Vitest or Jest.
- Supertest.
- Docker.
- React with TypeScript.

### Java

- Spring Boot.
- Spring Security.
- PostgreSQL.
- Redis.
- RabbitMQ or Kafka.
- Springdoc OpenAPI.
- JUnit and Testcontainers.
- Docker.
- React with TypeScript.

For the first project, use the stack you want to improve professionally. Do not switch backend frameworks in the middle of the MVP.

---

## 13. AI-agent handoff requirements

This MVP document and the Practical API Development Playbook are the required starting inputs. The AI agent should not begin implementation immediately.

### Required agent deliverables before coding

The agent must first produce:

1. Project brief.
2. Assumptions and open questions.
3. Detailed PRD.
4. Domain glossary.
5. Entity relationship model.
6. State-transition diagrams for tours, providers, and bookings.
7. Architecture decision record.
8. OpenAPI specification.
9. Database schema and migration plan.
10. Authorization matrix.
11. Threat model.
12. Error catalog.
13. Test plan.
14. Observability plan.
15. Deployment and rollback plan.
16. Implementation task breakdown.

Ask the agent to pause for review after these deliverables.

### Information you should provide if available

The agent can start with the MVP and Playbook, but these decisions improve the result:

- preferred backend language and framework,
- preferred database,
- preferred authentication provider,
- target deployment environment,
- image-storage choice,
- target country or market,
- currency,
- time zone,
- language requirements,
- whether booking requests reserve capacity immediately,
- whether providers are businesses, hotels, or individual partners,
- cancellation policy,
- maximum expected traffic,
- whether payment is completely excluded from the MVP,
- whether email notifications are excluded or simulated,
- preferred React stack and component library.

If these decisions are unknown, the agent should choose reasonable defaults and record them as assumptions instead of blocking all progress.

### Recommended initial defaults

```text
Backend: Node.js with NestJS or Fastify
Database: PostgreSQL
Cache: Redis, optional for MVP
Authentication: JWT with short-lived access tokens
Storage: local storage in development, object storage abstraction for production
API style: REST with OpenAPI
API version: /api/v1
Frontend: React with TypeScript and React Router
Testing: unit, integration, contract, and end-to-end tests
Deployment: Docker with a staging environment
Payments: excluded from MVP
Notifications: in-app or simulated initially
Availability: explicit tour dates, not recurring schedules
```

### Agent handoff prompt

```text
Use the provided Tour Package Marketplace MVP Specification and Practical API Development Playbook as the source of truth.

Build the backend first. Do not start the React frontend until the API contract is approved and the backend has tests, seed data, documentation, and a working local environment.

The system has exactly three roles:
- traveler,
- tour provider or partner,
- platform administrator.

Do not add tour-guide accounts, real payments, payouts, commissions, advanced recommendations, or recurring availability to the MVP.

Before coding, produce:
1. PRD.
2. Assumptions and open questions.
3. Domain model.
4. State diagrams for provider approval, tour moderation, and booking flow.
5. Architecture decision record.
6. OpenAPI contract.
7. Database schema and migrations.
8. Authorization matrix.
9. Threat model.
10. Error catalog.
11. Test plan.
12. Observability plan.
13. Deployment and rollback plan.
14. Small implementation tasks with acceptance criteria.

The API must support:
- authentication and profiles,
- provider approval,
- tour CRUD and moderation,
- public published-tour browsing,
- search, filters, sorting, and pagination,
- explicit tour dates and capacity,
- traveler booking requests,
- provider accept/reject/complete actions,
- traveler cancellation,
- reviews only for completed bookings,
- admin management,
- audit events.

Enforce backend authorization. Providers must access only their own tours and bookings. Travelers must access only their own bookings. Admin actions must be audited.

Use consistent errors, server-side validation, safe image upload rules, rate limits, request IDs, structured logs, and tests for ownership, capacity conflicts, invalid transitions, and unauthorized access.

Pause after the design deliverables and wait for approval before implementation.
```

---

## 14. Definition of done for the MVP

The MVP is ready when:

- travelers can register and browse published tours,
- providers can apply and wait for approval,
- approved providers can create and submit tours,
- administrators can approve or reject providers and tours,
- travelers can submit booking requests for available dates,
- capacity cannot be exceeded through concurrent requests,
- providers can accept, reject, and complete bookings,
- travelers can cancel eligible bookings,
- completed travelers can submit reviews,
- every role sees only permitted data,
- the API has OpenAPI documentation,
- validation and errors are consistent,
- audit events exist for important administrative actions,
- automated tests cover core and security flows,
- the React client uses the API contract,
- local setup is documented,
- staging deployment and rollback are documented.

This is the recommended first version: a small three-role marketplace with real ownership, moderation, booking, capacity, authorization, and React integration problems, without payment or multi-provider operational complexity.
