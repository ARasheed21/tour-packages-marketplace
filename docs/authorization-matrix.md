<!-- Written by backend/scripts/export_docs.py. Do not edit by hand. -->

# Authorization matrix

Who may call what. `backend/tests/security/test_access_matrix.py` calls every operation as every
kind of caller and compares the answers with these tables.

## Levels

| Level | Anonymous | Traveler | Provider, pending | Provider, rejected | Provider, suspended | Provider, approved | Admin | Suspended account |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **Anyone** | yes | yes | yes | yes | yes | yes | yes | yes |
| **Refresh cookie** | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED | 401 UNAUTHENTICATED |
| **Any signed-in user** | 401 UNAUTHENTICATED | yes | yes | yes | yes | yes | yes | 403 ACCOUNT_SUSPENDED |
| **Traveler** | 401 UNAUTHENTICATED | yes | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | 403 ACCOUNT_SUSPENDED |
| **Any provider** | 401 UNAUTHENTICATED | 403 FORBIDDEN | yes | yes | yes | yes | 403 FORBIDDEN | 403 ACCOUNT_SUSPENDED |
| **Provider, not suspended** | 401 UNAUTHENTICATED | 403 FORBIDDEN | yes | yes | 403 PROVIDER_SUSPENDED | yes | 403 FORBIDDEN | 403 ACCOUNT_SUSPENDED |
| **Approved provider** | 401 UNAUTHENTICATED | 403 FORBIDDEN | 403 PROVIDER_NOT_APPROVED | 403 PROVIDER_NOT_APPROVED | 403 PROVIDER_SUSPENDED | yes | 403 FORBIDDEN | 403 ACCOUNT_SUSPENDED |
| **Admin** | 401 UNAUTHENTICATED | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | 403 FORBIDDEN | yes | 403 ACCOUNT_SUSPENDED |

A refresh cookie is checked instead of an access token, so who the caller is does not matter there.
A suspended account is refused on its next request, even while its access token is still valid.

## Operations

"Only their own" means the operation answers `404 NOT_FOUND` for an object that belongs to somebody
else, exactly as if it did not exist. Lists only ever contain the caller's own objects.

| Operation | Level | Only their own |
| --- | --- | --- |
| `GET /health` | Anyone |  |
| `GET /ready` | Anyone |  |
| `POST /api/v1/auth/register` | Anyone |  |
| `POST /api/v1/auth/login` | Anyone |  |
| `POST /api/v1/auth/logout` | Anyone |  |
| `POST /api/v1/auth/forgot-password` | Anyone |  |
| `POST /api/v1/auth/reset-password` | Anyone |  |
| `POST /api/v1/payments/callbacks/paymob` | Anyone |  |
| `GET /api/v1/auth/google/nonce` | Anyone |  |
| `POST /api/v1/auth/google` | Anyone |  |
| `GET /api/v1/categories` | Anyone |  |
| `POST /api/v1/analytics/events` | Anyone |  |
| `POST /api/v1/website-errors` | Anyone |  |
| `GET /api/v1/destinations` | Anyone |  |
| `GET /api/v1/search/tours` | Anyone |  |
| `GET /api/v1/tour-features` | Anyone |  |
| `GET /api/v1/tours` | Anyone |  |
| `GET /api/v1/tours/{tour_id}` | Anyone |  |
| `GET /api/v1/tours/{tour_id}/dates` | Anyone |  |
| `GET /api/v1/tours/{tour_id}/reviews` | Anyone |  |
| `POST /api/v1/auth/refresh` | Refresh cookie |  |
| `GET /api/v1/auth/sessions` | Any signed-in user |  |
| `DELETE /api/v1/auth/sessions/{session_id}` | Any signed-in user |  |
| `POST /api/v1/auth/sessions/end-others` | Any signed-in user |  |
| `GET /api/v1/auth/identities` | Any signed-in user |  |
| `POST /api/v1/auth/identities/google` | Any signed-in user |  |
| `DELETE /api/v1/auth/identities/google` | Any signed-in user |  |
| `GET /api/v1/me` | Any signed-in user |  |
| `PATCH /api/v1/me` | Any signed-in user |  |
| `GET /api/v1/me/notification-preferences` | Any signed-in user |  |
| `PUT /api/v1/me/notification-preferences` | Any signed-in user |  |
| `GET /api/v1/notifications` | Any signed-in user |  |
| `GET /api/v1/notifications/unread-count` | Any signed-in user |  |
| `POST /api/v1/notifications/{notification_id}/read` | Any signed-in user |  |
| `POST /api/v1/notifications/read-all` | Any signed-in user |  |
| `POST /api/v1/media/uploads` | Any signed-in user |  |
| `PUT /api/v1/media/{media_id}/content` | Any signed-in user |  |
| `POST /api/v1/media/{media_id}/complete` | Any signed-in user |  |
| `GET /api/v1/media/{media_id}` | Any signed-in user |  |
| `DELETE /api/v1/media/{media_id}` | Any signed-in user |  |
| `GET /api/v1/me/bookings` | Traveler |  |
| `POST /api/v1/bookings` | Traveler |  |
| `GET /api/v1/bookings/{booking_id}` | Traveler | yes |
| `POST /api/v1/bookings/{booking_id}/cancel` | Traveler | yes |
| `POST /api/v1/bookings/{booking_id}/report-problem` | Traveler | yes |
| `GET /api/v1/bookings/{booking_id}/payment` | Traveler | yes |
| `POST /api/v1/bookings/{booking_id}/payment` | Traveler | yes |
| `POST /api/v1/bookings/{booking_id}/payment/check` | Traveler | yes |
| `POST /api/v1/bookings/{booking_id}/reviews` | Traveler | yes |
| `GET /api/v1/cancellation-policies` | Any provider |  |
| `GET /api/v1/provider/profile` | Any provider |  |
| `POST /api/v1/provider/profile/resubmit` | Any provider |  |
| `GET /api/v1/provider/tours` | Any provider |  |
| `GET /api/v1/provider/tours/{tour_id}` | Any provider | yes |
| `GET /api/v1/provider/tours/{tour_id}/dates` | Any provider | yes |
| `GET /api/v1/provider/bookings` | Any provider |  |
| `GET /api/v1/provider/bookings/{booking_id}` | Any provider | yes |
| `GET /api/v1/provider/balance` | Any provider |  |
| `GET /api/v1/provider/earnings` | Any provider |  |
| `GET /api/v1/provider/payouts` | Any provider |  |
| `GET /api/v1/provider/payouts/{payout_id}` | Any provider | yes |
| `POST /api/v1/provider/payouts/{payout_id}/confirm` | Any provider | yes |
| `POST /api/v1/provider/payouts/{payout_id}/report-problem` | Any provider | yes |
| `GET /api/v1/provider/analytics/overview` | Any provider |  |
| `GET /api/v1/provider/analytics/tours` | Any provider |  |
| `GET /api/v1/provider/analytics/funnel` | Any provider |  |
| `PATCH /api/v1/provider/profile` | Provider, not suspended |  |
| `PUT /api/v1/provider/payout-details` | Provider, not suspended |  |
| `POST /api/v1/provider/tours` | Approved provider |  |
| `PATCH /api/v1/provider/tours/{tour_id}` | Approved provider | yes |
| `DELETE /api/v1/provider/tours/{tour_id}` | Approved provider | yes |
| `PUT /api/v1/provider/tours/{tour_id}/cancellation-policy` | Approved provider | yes |
| `PATCH /api/v1/provider/tours/{tour_id}/features` | Approved provider | yes |
| `PUT /api/v1/provider/tours/{tour_id}/price` | Approved provider | yes |
| `PUT /api/v1/provider/tours/{tour_id}/lowest-price` | Approved provider | yes |
| `POST /api/v1/provider/tours/{tour_id}/price-suggestions` | Approved provider | yes |
| `POST /api/v1/provider/price-suggestions/{suggestion_id}/dismiss` | Approved provider | yes |
| `POST /api/v1/provider/price-suggestions/{suggestion_id}/use` | Approved provider | yes |
| `POST /api/v1/provider/tours/{tour_id}/submit-review` | Approved provider | yes |
| `POST /api/v1/provider/tours/{tour_id}/unpublish` | Approved provider | yes |
| `POST /api/v1/provider/tours/{tour_id}/dates` | Approved provider | yes |
| `PATCH /api/v1/provider/tour-dates/{tour_date_id}` | Approved provider | yes |
| `POST /api/v1/provider/tours/{tour_id}/images` | Approved provider | yes |
| `PATCH /api/v1/provider/tours/{tour_id}/images/order` | Approved provider | yes |
| `DELETE /api/v1/provider/tours/{tour_id}/images/{image_id}` | Approved provider | yes |
| `POST /api/v1/provider/bookings/{booking_id}/accept` | Approved provider | yes |
| `POST /api/v1/provider/bookings/{booking_id}/reject` | Approved provider | yes |
| `POST /api/v1/provider/bookings/{booking_id}/cancel` | Approved provider | yes |
| `POST /api/v1/provider/bookings/{booking_id}/complete` | Approved provider | yes |
| `POST /api/v1/provider/bookings/{booking_id}/no-show` | Approved provider | yes |
| `POST /api/v1/admin/announcements` | Admin |  |
| `GET /api/v1/admin/blocks` | Admin |  |
| `POST /api/v1/admin/blocks` | Admin |  |
| `DELETE /api/v1/admin/blocks/{block_id}` | Admin |  |
| `GET /api/v1/admin/api-keys` | Admin |  |
| `POST /api/v1/admin/api-keys` | Admin |  |
| `DELETE /api/v1/admin/api-keys/{key_id}` | Admin |  |
| `GET /api/v1/admin/analytics/health` | Admin |  |
| `GET /api/v1/admin/analytics/overview` | Admin |  |
| `GET /api/v1/admin/analytics/tours` | Admin |  |
| `GET /api/v1/admin/analytics/funnel` | Admin |  |
| `GET /api/v1/admin/analytics/traffic` | Admin |  |
| `GET /api/v1/admin/analytics/demand` | Admin |  |
| `GET /api/v1/admin/audit-events` | Admin |  |
| `GET /api/v1/admin/audit-events/verify` | Admin |  |
| `GET /api/v1/admin/bookings` | Admin |  |
| `GET /api/v1/admin/bookings/{booking_id}` | Admin |  |
| `PATCH /api/v1/admin/bookings/{booking_id}` | Admin |  |
| `GET /api/v1/admin/bookings/{booking_id}/payment` | Admin |  |
| `GET /api/v1/admin/cancellation-policies` | Admin |  |
| `POST /api/v1/admin/cancellation-policies` | Admin |  |
| `PATCH /api/v1/admin/cancellation-policies/{policy_id}` | Admin |  |
| `GET /api/v1/admin/categories` | Admin |  |
| `POST /api/v1/admin/categories` | Admin |  |
| `PATCH /api/v1/admin/categories/{category_id}` | Admin |  |
| `GET /api/v1/admin/destinations` | Admin |  |
| `POST /api/v1/admin/destinations` | Admin |  |
| `PATCH /api/v1/admin/destinations/{destination_id}` | Admin |  |
| `GET /api/v1/admin/events` | Admin |  |
| `GET /api/v1/admin/media` | Admin |  |
| `GET /api/v1/admin/media/usage` | Admin |  |
| `DELETE /api/v1/admin/media/{media_id}` | Admin |  |
| `POST /api/v1/admin/events/{event_id}/retry` | Admin |  |
| `GET /api/v1/admin/exchange-rates` | Admin |  |
| `POST /api/v1/admin/exchange-rates/{rate_id}/confirm` | Admin |  |
| `GET /api/v1/admin/notifications` | Admin |  |
| `POST /api/v1/admin/notifications` | Admin |  |
| `GET /api/v1/admin/notifications/{notification_id}` | Admin |  |
| `POST /api/v1/admin/notifications/{notification_id}/retry` | Admin |  |
| `GET /api/v1/admin/payments` | Admin |  |
| `POST /api/v1/admin/payments/{payment_id}/refunds` | Admin |  |
| `POST /api/v1/admin/payments/refunds/{refund_id}/retry` | Admin |  |
| `POST /api/v1/admin/payments/refunds/{refund_id}/finish` | Admin |  |
| `GET /api/v1/admin/payouts` | Admin |  |
| `POST /api/v1/admin/payouts` | Admin |  |
| `GET /api/v1/admin/payouts/ready` | Admin |  |
| `GET /api/v1/admin/payouts/ready/{provider_id}` | Admin |  |
| `GET /api/v1/admin/payouts/{payout_id}` | Admin |  |
| `POST /api/v1/admin/payouts/{payout_id}/refresh` | Admin |  |
| `POST /api/v1/admin/payouts/{payout_id}/settlement` | Admin |  |
| `POST /api/v1/admin/payouts/{payout_id}/issue` | Admin |  |
| `POST /api/v1/admin/payouts/{payout_id}/cancel` | Admin |  |
| `POST /api/v1/admin/payouts/{payout_id}/solve` | Admin |  |
| `GET /api/v1/admin/pricing/report` | Admin |  |
| `GET /api/v1/admin/providers` | Admin |  |
| `GET /api/v1/admin/providers/{provider_id}` | Admin |  |
| `POST /api/v1/admin/providers/{provider_id}/approve` | Admin |  |
| `POST /api/v1/admin/providers/{provider_id}/reject` | Admin |  |
| `POST /api/v1/admin/providers/{provider_id}/suspend` | Admin |  |
| `PUT /api/v1/admin/providers/{provider_id}/online-payments` | Admin |  |
| `GET /api/v1/admin/providers/{provider_id}/balance` | Admin |  |
| `POST /api/v1/admin/providers/{provider_id}/payout-details/reveal` | Admin |  |
| `GET /api/v1/admin/reviews` | Admin |  |
| `POST /api/v1/admin/reviews/{review_id}/hide` | Admin |  |
| `POST /api/v1/admin/reviews/{review_id}/restore` | Admin |  |
| `GET /api/v1/admin/search/report` | Admin |  |
| `GET /api/v1/admin/settings` | Admin |  |
| `PATCH /api/v1/admin/settings` | Admin |  |
| `GET /api/v1/admin/tours` | Admin |  |
| `GET /api/v1/admin/tours/{tour_id}` | Admin |  |
| `GET /api/v1/admin/tours/{tour_id}/dates` | Admin |  |
| `PATCH /api/v1/admin/tours/{tour_id}/dates/{tour_date_id}` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/approve` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/reject` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/hide` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/restore` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/archive` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/feature` | Admin |  |
| `POST /api/v1/admin/tours/{tour_id}/unfeature` | Admin |  |
| `GET /api/v1/admin/users` | Admin |  |
| `GET /api/v1/admin/users/{user_id}` | Admin |  |
| `PATCH /api/v1/admin/users/{user_id}/status` | Admin |  |
| `POST /api/v1/admin/users/{user_id}/end-sessions` | Admin |  |

`GET /metrics` is not part of the API contract. It is open on a developer's machine. When hosted it
needs the token in `METRICS_TOKEN`, and without that setting it answers 404.
