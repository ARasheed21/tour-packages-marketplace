"""Who may call each operation. The tests call every operation as every kind of caller and
compare, and docs/authorization-matrix.md is written from this table."""

from enum import StrEnum


class Caller(StrEnum):
    anonymous = "Anonymous"
    traveler = "Traveler"
    pending = "Provider, pending"
    rejected = "Provider, rejected"
    suspended_provider = "Provider, suspended"
    approved = "Provider, approved"
    admin = "Admin"
    suspended_user = "Suspended account"


class Access(StrEnum):
    public = "Anyone"
    session = "Refresh cookie"
    user = "Any signed-in user"
    traveler = "Traveler"
    provider = "Any provider"
    profile_editor = "Provider, not suspended"
    approved = "Approved provider"
    admin = "Admin"


_SIGNED_OUT = {
    Caller.anonymous: "401 UNAUTHENTICATED",
    Caller.suspended_user: "403 ACCOUNT_SUSPENDED",
}
_WRONG_ROLE = "403 FORBIDDEN"
_PROVIDERS = (Caller.pending, Caller.rejected, Caller.suspended_provider, Caller.approved)
_PROVIDER_ONLY = _SIGNED_OUT | {Caller.traveler: _WRONG_ROLE, Caller.admin: _WRONG_ROLE}
_SUSPENDED = {Caller.suspended_provider: "403 PROVIDER_SUSPENDED"}

# What each level answers to the callers it turns away. Everyone else gets in.
REFUSED: dict[Access, dict[Caller, str]] = {
    Access.public: {},
    Access.session: dict.fromkeys(Caller, "401 UNAUTHENTICATED"),  # the cookie decides, not who
    Access.user: _SIGNED_OUT,
    Access.traveler: _SIGNED_OUT | dict.fromkeys((*_PROVIDERS, Caller.admin), _WRONG_ROLE),
    Access.provider: _PROVIDER_ONLY,
    Access.profile_editor: _PROVIDER_ONLY | _SUSPENDED,
    Access.approved: _PROVIDER_ONLY
    | _SUSPENDED
    | dict.fromkeys((Caller.pending, Caller.rejected), "403 PROVIDER_NOT_APPROVED"),
    Access.admin: _SIGNED_OUT | dict.fromkeys((*_PROVIDERS, Caller.traveler), _WRONG_ROLE),
}

_OPERATIONS: dict[Access, str] = {
    Access.public: """
        GET /health
        GET /ready
        POST /api/v1/auth/register
        POST /api/v1/auth/login
        POST /api/v1/auth/logout
        POST /api/v1/auth/forgot-password
        POST /api/v1/auth/reset-password
        POST /api/v1/payments/callbacks/paymob
        GET /api/v1/auth/google/nonce
        POST /api/v1/auth/google
        GET /api/v1/categories
        POST /api/v1/analytics/events
        POST /api/v1/website-errors
        GET /api/v1/destinations
        GET /api/v1/search/tours
        GET /api/v1/tour-features
        GET /api/v1/tours
        GET /api/v1/tours/{tour_id}
        GET /api/v1/tours/{tour_id}/dates
        GET /api/v1/tours/{tour_id}/reviews
    """,
    Access.session: """
        POST /api/v1/auth/refresh
    """,
    Access.user: """
        GET /api/v1/auth/sessions
        DELETE /api/v1/auth/sessions/{session_id}
        POST /api/v1/auth/sessions/end-others
        GET /api/v1/auth/identities
        POST /api/v1/auth/identities/google
        DELETE /api/v1/auth/identities/google
        GET /api/v1/me
        PATCH /api/v1/me
        GET /api/v1/me/notification-preferences
        PUT /api/v1/me/notification-preferences
        GET /api/v1/notifications
        GET /api/v1/notifications/unread-count
        POST /api/v1/notifications/{notification_id}/read
        POST /api/v1/notifications/read-all
        POST /api/v1/media/uploads
        PUT /api/v1/media/{media_id}/content
        POST /api/v1/media/{media_id}/complete
        GET /api/v1/media/{media_id}
        DELETE /api/v1/media/{media_id}
    """,
    Access.traveler: """
        GET /api/v1/me/bookings
        POST /api/v1/bookings
        GET /api/v1/bookings/{booking_id}
        POST /api/v1/bookings/{booking_id}/cancel
        POST /api/v1/bookings/{booking_id}/report-problem
        GET /api/v1/bookings/{booking_id}/payment
        POST /api/v1/bookings/{booking_id}/payment
        POST /api/v1/bookings/{booking_id}/payment/check
        POST /api/v1/bookings/{booking_id}/reviews
    """,
    Access.provider: """
        GET /api/v1/cancellation-policies
        GET /api/v1/provider/profile
        POST /api/v1/provider/profile/resubmit
        GET /api/v1/provider/tours
        GET /api/v1/provider/tours/{tour_id}
        GET /api/v1/provider/tours/{tour_id}/dates
        GET /api/v1/provider/bookings
        GET /api/v1/provider/bookings/{booking_id}
        GET /api/v1/provider/balance
        GET /api/v1/provider/earnings
        GET /api/v1/provider/payouts
        GET /api/v1/provider/payouts/{payout_id}
        POST /api/v1/provider/payouts/{payout_id}/confirm
        POST /api/v1/provider/payouts/{payout_id}/report-problem
        GET /api/v1/provider/analytics/overview
        GET /api/v1/provider/analytics/tours
        GET /api/v1/provider/analytics/funnel
    """,
    Access.profile_editor: """
        PATCH /api/v1/provider/profile
        PUT /api/v1/provider/payout-details
    """,
    Access.approved: """
        POST /api/v1/provider/tours
        PATCH /api/v1/provider/tours/{tour_id}
        DELETE /api/v1/provider/tours/{tour_id}
        PUT /api/v1/provider/tours/{tour_id}/cancellation-policy
        PATCH /api/v1/provider/tours/{tour_id}/features
        PUT /api/v1/provider/tours/{tour_id}/price
        PUT /api/v1/provider/tours/{tour_id}/lowest-price
        POST /api/v1/provider/tours/{tour_id}/price-suggestions
        POST /api/v1/provider/price-suggestions/{suggestion_id}/dismiss
        POST /api/v1/provider/price-suggestions/{suggestion_id}/use
        POST /api/v1/provider/tours/{tour_id}/submit-review
        POST /api/v1/provider/tours/{tour_id}/unpublish
        POST /api/v1/provider/tours/{tour_id}/dates
        PATCH /api/v1/provider/tour-dates/{tour_date_id}
        POST /api/v1/provider/tours/{tour_id}/images
        PATCH /api/v1/provider/tours/{tour_id}/images/order
        DELETE /api/v1/provider/tours/{tour_id}/images/{image_id}
        POST /api/v1/provider/bookings/{booking_id}/accept
        POST /api/v1/provider/bookings/{booking_id}/reject
        POST /api/v1/provider/bookings/{booking_id}/cancel
        POST /api/v1/provider/bookings/{booking_id}/complete
        POST /api/v1/provider/bookings/{booking_id}/no-show
    """,
    Access.admin: """
        POST /api/v1/admin/announcements
        GET /api/v1/admin/blocks
        POST /api/v1/admin/blocks
        DELETE /api/v1/admin/blocks/{block_id}
        GET /api/v1/admin/api-keys
        POST /api/v1/admin/api-keys
        DELETE /api/v1/admin/api-keys/{key_id}
        GET /api/v1/admin/analytics/health
        GET /api/v1/admin/analytics/overview
        GET /api/v1/admin/analytics/tours
        GET /api/v1/admin/analytics/funnel
        GET /api/v1/admin/analytics/traffic
        GET /api/v1/admin/analytics/demand
        GET /api/v1/admin/audit-events
        GET /api/v1/admin/audit-events/verify
        GET /api/v1/admin/bookings
        GET /api/v1/admin/bookings/{booking_id}
        PATCH /api/v1/admin/bookings/{booking_id}
        GET /api/v1/admin/bookings/{booking_id}/payment
        GET /api/v1/admin/cancellation-policies
        POST /api/v1/admin/cancellation-policies
        PATCH /api/v1/admin/cancellation-policies/{policy_id}
        GET /api/v1/admin/categories
        POST /api/v1/admin/categories
        PATCH /api/v1/admin/categories/{category_id}
        GET /api/v1/admin/destinations
        POST /api/v1/admin/destinations
        PATCH /api/v1/admin/destinations/{destination_id}
        GET /api/v1/admin/events
        GET /api/v1/admin/media
        GET /api/v1/admin/media/usage
        DELETE /api/v1/admin/media/{media_id}
        POST /api/v1/admin/events/{event_id}/retry
        GET /api/v1/admin/exchange-rates
        POST /api/v1/admin/exchange-rates/{rate_id}/confirm
        GET /api/v1/admin/notifications
        POST /api/v1/admin/notifications
        GET /api/v1/admin/notifications/{notification_id}
        POST /api/v1/admin/notifications/{notification_id}/retry
        GET /api/v1/admin/payments
        POST /api/v1/admin/payments/{payment_id}/refunds
        POST /api/v1/admin/payments/refunds/{refund_id}/retry
        POST /api/v1/admin/payments/refunds/{refund_id}/finish
        GET /api/v1/admin/payouts
        POST /api/v1/admin/payouts
        GET /api/v1/admin/payouts/ready
        GET /api/v1/admin/payouts/ready/{provider_id}
        GET /api/v1/admin/payouts/{payout_id}
        POST /api/v1/admin/payouts/{payout_id}/refresh
        POST /api/v1/admin/payouts/{payout_id}/settlement
        POST /api/v1/admin/payouts/{payout_id}/issue
        POST /api/v1/admin/payouts/{payout_id}/cancel
        POST /api/v1/admin/payouts/{payout_id}/solve
        GET /api/v1/admin/pricing/report
        GET /api/v1/admin/providers
        GET /api/v1/admin/providers/{provider_id}
        POST /api/v1/admin/providers/{provider_id}/approve
        POST /api/v1/admin/providers/{provider_id}/reject
        POST /api/v1/admin/providers/{provider_id}/suspend
        PUT /api/v1/admin/providers/{provider_id}/online-payments
        GET /api/v1/admin/providers/{provider_id}/balance
        POST /api/v1/admin/providers/{provider_id}/payout-details/reveal
        GET /api/v1/admin/reviews
        POST /api/v1/admin/reviews/{review_id}/hide
        POST /api/v1/admin/reviews/{review_id}/restore
        GET /api/v1/admin/search/report
        GET /api/v1/admin/settings
        PATCH /api/v1/admin/settings
        GET /api/v1/admin/tours
        GET /api/v1/admin/tours/{tour_id}
        GET /api/v1/admin/tours/{tour_id}/dates
        PATCH /api/v1/admin/tours/{tour_id}/dates/{tour_date_id}
        POST /api/v1/admin/tours/{tour_id}/approve
        POST /api/v1/admin/tours/{tour_id}/reject
        POST /api/v1/admin/tours/{tour_id}/hide
        POST /api/v1/admin/tours/{tour_id}/restore
        POST /api/v1/admin/tours/{tour_id}/archive
        POST /api/v1/admin/tours/{tour_id}/feature
        POST /api/v1/admin/tours/{tour_id}/unfeature
        GET /api/v1/admin/users
        GET /api/v1/admin/users/{user_id}
        PATCH /api/v1/admin/users/{user_id}/status
        POST /api/v1/admin/users/{user_id}/end-sessions
    """,
}
ACCESS: dict[str, Access] = {
    line.strip(): access
    for access, lines in _OPERATIONS.items()
    for line in lines.strip().splitlines()
}

_HAS_OWNER = (Access.traveler, Access.provider, Access.approved)


def is_owned(operation: str) -> bool:
    """The operation names an object of one traveler or provider. Others get 404 for it."""
    return "{" in operation and ACCESS[operation] in _HAS_OWNER
