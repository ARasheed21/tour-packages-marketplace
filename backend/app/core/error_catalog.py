"""Every error code the API can answer with. docs/error-catalog.md is written from this list."""

from typing import Any, NamedTuple

from app.gateway.errors import GATEWAY_ERRORS


class ErrorInfo(NamedTuple):
    status: int
    code: str
    meaning: str


CATALOG = (
    ErrorInfo(400, "BAD_REQUEST", "The body could not be read, for example a broken file upload."),
    ErrorInfo(401, "INVALID_CREDENTIALS", "The email or the password is wrong."),
    ErrorInfo(401, "INVALID_SIGNATURE", "The message is not signed by the payment company."),
    ErrorInfo(401, "REFRESH_TOKEN_REUSED", "An old refresh token came back. Log in again."),
    ErrorInfo(401, "TOKEN_EXPIRED", "The access token has expired. Refresh it and try again."),
    ErrorInfo(401, "UNAUTHENTICATED", "There is no valid access token or refresh cookie."),
    ErrorInfo(403, "ACCOUNT_SUSPENDED", "An admin suspended this account."),
    ErrorInfo(403, "FORBIDDEN", "Accounts with this role may not do this."),
    ErrorInfo(403, "PROVIDER_NOT_APPROVED", "The provider profile is pending or rejected."),
    ErrorInfo(403, "PROVIDER_SUSPENDED", "An admin suspended this provider."),
    ErrorInfo(404, "NOT_FOUND", "It does not exist, or it belongs to somebody else."),
    ErrorInfo(405, "METHOD_NOT_ALLOWED", "This address does not support this method."),
    ErrorInfo(
        409, "ACCOUNT_SUSPENDED", "The provider's account is suspended. Reactivate it first."
    ),
    ErrorInfo(
        409,
        "CANCELLATION_PENALTY_CHANGED",
        "Cancelling costs another amount than the one confirmed. `details` has the present one.",
    ),
    ErrorInfo(
        409,
        "CANCELLATION_POLICY_CHANGED",
        "The tour has another cancellation policy now. `details.cancellation_terms` has it.",
    ),
    ErrorInfo(
        409,
        "CANCELLATION_POLICY_INACTIVE",
        "The policy is switched off, or it is the default, which has to stay on.",
    ),
    ErrorInfo(409, "CANCELLATION_WINDOW_CLOSED", "The tour has started, so it is too late."),
    ErrorInfo(409, "CANNOT_CHANGE_OWN_STATUS", "Admins cannot suspend or reactivate themselves."),
    ErrorInfo(409, "CAPACITY_BELOW_RESERVED", "More places than that are already reserved."),
    ErrorInfo(409, "EMAIL_ALREADY_REGISTERED", "There is already an account with this email."),
    ErrorInfo(409, "IDEMPOTENCY_CONFLICT", "The key was already used for a different request."),
    ErrorInfo(409, "INSUFFICIENT_CAPACITY", "The tour date does not have enough places left."),
    ErrorInfo(409, "INVALID_STATE_TRANSITION", "The current status does not allow this action."),
    ErrorInfo(409, "MEDIA_ALREADY_ATTACHED", "The file is already in use."),
    ErrorInfo(409, "MEDIA_NOT_READY", "The file is not processed yet. Wait for status `ready`."),
    ErrorInfo(409, "MEDIA_NOT_UPLOADED", "Complete was called before the file arrived."),
    ErrorInfo(
        409, "MEDIA_QUOTA_EXCEEDED", "The owner has no storage left for this kind of upload."
    ),
    ErrorInfo(409, "MEDIA_STORAGE_FULL", "The storage for all uploads is nearly full."),
    ErrorInfo(409, "NAME_TAKEN", "Another category or cancellation policy has this name."),
    ErrorInfo(409, "NOTHING_TO_REFUND", "Nothing was paid, or all of it went back already."),
    ErrorInfo(409, "NOTHING_TO_RETRY", "The notification has no failed email to send again."),
    ErrorInfo(409, "PAYMENT_DEADLINE_PASSED", "The time to pay this booking is over."),
    ErrorInfo(
        409, "PAYMENT_NOT_DUE", "The booking isn't waiting for a payment, or is paid already."
    ),
    ErrorInfo(
        409, "PAYMENT_STARTING", "Another tab is preparing the payment page. Try again shortly."
    ),
    ErrorInfo(
        409,
        "PAYMENT_UNAVAILABLE",
        "Paying online isn't possible right now: it is off, there is no exchange rate, or the "
        "payment company doesn't answer.",
    ),
    ErrorInfo(
        409,
        "PAYOUT_ACCOUNT_NOT_READY",
        "The provider has no bank account yet, or it changed less than 3 days ago.",
    ),
    ErrorInfo(
        409,
        "PAYOUT_CHANGED",
        "Its bookings, their amounts or the bank account changed. Look at the payout again.",
    ),
    ErrorInfo(
        409,
        "PAYOUT_DETAILS_UNAVAILABLE",
        "Bank details can't be saved or read: PAYOUT_DETAILS_KEY is missing or another one.",
    ),
    ErrorInfo(409, "PAYOUT_NOTHING_READY", "The provider has nothing that can be paid out."),
    ErrorInfo(409, "PROVIDER_NOT_APPROVED", "The provider of this tour is not approved."),
    ErrorInfo(
        409, "REFUND_LEFT_CHANGED", "Another refund was made after the admin opened the payment."
    ),
    ErrorInfo(409, "REFUND_NOT_STUCK", "The refund doesn't need an admin's decision any more."),
    ErrorInfo(409, "REFUND_MAY_ARRIVE", "The last try got no answer. Wait until `details.until`."),
    ErrorInfo(409, "REVIEW_ALREADY_EXISTS", "The traveler has reviewed this tour already."),
    ErrorInfo(409, "REVIEW_NOT_ALLOWED", "Only completed bookings can be reviewed."),
    ErrorInfo(409, "SLUG_TAKEN", "Another item has this slug."),
    ErrorInfo(
        409, "SUGGESTION_OUTDATED", "The price suggestion was used or ended, or is another one now."
    ),
    ErrorInfo(409, "TOO_MANY_IMAGES", "The tour has as many images as it may have."),
    ErrorInfo(409, "TOO_MANY_OPEN_REQUESTS", "The traveler has as many open requests as allowed."),
    ErrorInfo(409, "TOUR_CHANGED", "The tour was submitted again after the admin opened it."),
    ErrorInfo(409, "TOUR_DATE_EXISTS", "The tour already has this date."),
    ErrorInfo(409, "DATE_HAS_BOOKINGS", "Dates with open bookings keep their time. Ask an admin."),
    ErrorInfo(409, "TOUR_DATE_PASSED", "The tour date has already started."),
    ErrorInfo(
        409, "DATE_ALREADY_REQUESTED", "The traveler has an open request: `details.booking_id`."
    ),
    ErrorInfo(409, "PRICE_CHANGED", "The tour date has the price in `details` now."),
    ErrorInfo(409, "TOUR_NOT_ENDED", "This can be done once the tour has ended."),
    ErrorInfo(409, "TOUR_NOT_STARTED", "This can be done once the tour has started."),
    ErrorInfo(409, "COMPLETION_HELD", "The traveler reported a problem: our team decides."),
    ErrorInfo(
        409, "PROBLEM_WINDOW_CLOSED", "It is too late to report a problem with this booking."
    ),
    ErrorInfo(409, "REVIEW_EXISTS_FOR_BOOKING", "A reviewed booking can't become a no-show."),
    ErrorInfo(409, "TOUR_TIME_ZONE_MISSING", "Set the tour's time zone before adding dates."),
    ErrorInfo(409, "TOUR_DATE_UNAVAILABLE", "The tour date is closed, cancelled or in the past."),
    ErrorInfo(409, "TOUR_NOT_DELETABLE", "Only draft tours can be deleted."),
    ErrorInfo(409, "TOUR_NOT_EDITABLE", "The tour cannot be edited in its current status."),
    ErrorInfo(409, "TOO_MANY_TOURS", "The provider has the most tours that are allowed."),
    ErrorInfo(409, "TOUR_NOT_PUBLISHED", "Only published tours can be featured."),
    ErrorInfo(413, "MEDIA_TOO_LARGE", "The file is larger than this kind of upload takes."),
    ErrorInfo(
        413,
        "PAYLOAD_TOO_LARGE",
        "The body is over 1 MB, the image over 5 MB or the file over 10 MB.",
    ),
    ErrorInfo(415, "MEDIA_TYPE_NOT_ALLOWED", "This kind of upload does not take this file type."),
    ErrorInfo(
        415,
        "UNSUPPORTED_MEDIA_TYPE",
        "The body is not JSON, or the image is not a JPEG, PNG or WebP file.",
    ),
    ErrorInfo(422, "DATE_IN_PAST", "A tour date must start in the future."),
    ErrorInfo(422, "DATE_TOO_FAR", "A tour date can be at most two years ahead."),
    ErrorInfo(422, "GROUP_TOO_LARGE", "The tour does not take groups of this size."),
    ErrorInfo(422, "IMAGE_TOO_LARGE", "The image has too many pixels."),
    ErrorInfo(422, "INVALID_CATEGORY", "The category does not exist or is inactive."),
    ErrorInfo(422, "INVALID_CURSOR", "The cursor is damaged or belongs to another sort order."),
    ErrorInfo(422, "INVALID_DESTINATION", "The destination does not exist or is inactive."),
    ErrorInfo(422, "INVALID_IMAGE_ORDER", "The list must name every image of the tour once."),
    ErrorInfo(422, "INVALID_RESET_TOKEN", "The reset code is wrong, used or expired."),
    ErrorInfo(422, "INVALID_SLUG", "No slug can be made from this name. Send one."),
    ErrorInfo(422, "INVALID_TIME_ZONE", "Not a time zone we know. Use an IANA name."),
    ErrorInfo(422, "MEDIA_SIZE_MISMATCH", "The file that arrived is not the announced size."),
    ErrorInfo(422, "MEDIA_WRONG_PURPOSE", "No such upload purpose, or the file is for another."),
    ErrorInfo(
        422, "PAYOUT_REASON_REQUIRED", "A receipt can only be cancelled with a reason for it."
    ),
    ErrorInfo(422, "PAYOUT_WAIT_TOO_SHORT", "With real payments, payouts wait at least 14 days."),
    ErrorInfo(422, "PHONE_REQUIRED", "A phone number is needed to pay online."),
    ErrorInfo(422, "PREFERENCE_LOCKED", "Emails of this category cannot be turned on or off."),
    ErrorInfo(
        422,
        "TEMPLATE_DATA_INVALID",
        "`data` does not fit the notification type. `details.missing` lists absent variables, "
        "or `details.part` names the text that could not be written.",
    ),
    ErrorInfo(
        422, "TIME_NOT_IN_ZONE", "That start time doesn't exist that day (clocks go forward)."
    ),
    ErrorInfo(422, "REFUND_TOO_LARGE", "The refund is more than what is left of the payment."),
    ErrorInfo(422, "TOUR_INCOMPLETE", "Required fields are missing. `details.missing` lists them."),
    ErrorInfo(
        422, "TRANSFER_DATE_INVALID", "The transfer is in the future, or more than 60 days ago."
    ),
    ErrorInfo(422, "UNKNOWN_TEMPLATE", "There is no notification type with this name."),
    ErrorInfo(422, "VALIDATION_ERROR", "Fields are missing or wrong. `details` lists them."),
    ErrorInfo(429, "RATE_LIMITED", "Too many requests. Wait for `Retry-After` seconds."),
    ErrorInfo(500, "INTERNAL_ERROR", "Something broke. Report the `request_id`."),
    ErrorInfo(503, "DB_UNAVAILABLE", "The database cannot be reached."),
    ErrorInfo(503, "SERVER_BUSY", "Too many requests at once. Try again after `Retry-After`."),
    ErrorInfo(403, "PASSWORD_SIGN_IN_REQUIRED", "Sign in with the password to connect Google."),
    ErrorInfo(403, "WRONG_PASSWORD", "The password sent to confirm this change is wrong."),
    ErrorInfo(409, "PASSWORD_NOT_SET", "This needs a password. Set one with the password reset."),
    ErrorInfo(403, "ADMIN_PASSWORD_ONLY", "Admins sign in with their password, not with Google."),
    ErrorInfo(
        409,
        "ACCOUNT_EXISTS_LINK_REQUIRED",
        "The Google account's email has an account. Sign in with its password, then connect.",
    ),
    ErrorInfo(409, "IDENTITY_ALREADY_LINKED", "That Google account is connected to an account."),
    ErrorInfo(409, "LAST_SIGN_IN_METHOD", "Google is the only way in. Set a password first."),
    ErrorInfo(409, "BLOCK_EXISTS", "This address or network is already blocked."),
    ErrorInfo(409, "TOO_MANY_BLOCKS", "The block list is full (1000 entries)."),
    ErrorInfo(422, "BLOCK_OWN_ADDRESS", "The network holds your own address."),
    ErrorInfo(422, "BLOCK_TOO_WIDE", "A /0 network would block everyone."),
    *(ErrorInfo(*error) for error in GATEWAY_ERRORS),
)
_STATUSES: dict[str, list[int]] = {}
for _error in CATALOG:
    _STATUSES.setdefault(_error.code, []).append(_error.status)
_MEANINGS = {(e.status, e.code): e.meaning for e in CATALOG}

# What an approved provider's routes answer to other providers.
UNAPPROVED = ((403, "PROVIDER_NOT_APPROVED"), (403, "PROVIDER_SUSPENDED"))

Responses = dict[int | str, dict[str, Any]]


def documents(*codes: str | tuple[int, str]) -> Responses:
    """The `responses=` of a route that can answer with these codes.

    Codes with two statuses need theirs: (409, "ACCOUNT_SUSPENDED"). What follows from the
    route itself, such as 401 or 422, is added by app/core/openapi.py."""
    responses: Responses = {}
    for item in codes:
        if isinstance(item, str):
            [status], code = _STATUSES[item], item
        else:
            status, code = item
        responses.setdefault(status, {"description": "", "x-error-codes": []})
        responses[status]["x-error-codes"].append(code)
    return responses


def describe(status: int, codes: list[str]) -> str:
    return "\n".join(f"- `{code}`: {_MEANINGS[status, code]}" for code in codes)
