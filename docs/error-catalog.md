<!-- Written by backend/scripts/export_docs.py. Do not edit by hand. -->

# Error catalog

Every error has the same shape: `{"error": {"code", "message", "details", "request_id"}}`.
Decide on `code`. `message` is for people and its wording may change.
The codes of each operation are in `x-error-codes` of the [API contract](openapi.json).

| Status | Code | Meaning |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | The body could not be read, for example a broken file upload. |
| 401 | `INVALID_CREDENTIALS` | The email or the password is wrong. |
| 401 | `INVALID_SIGNATURE` | The message is not signed by the payment company. |
| 401 | `REFRESH_TOKEN_REUSED` | An old refresh token came back. Log in again. |
| 401 | `TOKEN_EXPIRED` | The access token has expired. Refresh it and try again. |
| 401 | `UNAUTHENTICATED` | There is no valid access token or refresh cookie. |
| 403 | `ACCOUNT_SUSPENDED` | An admin suspended this account. |
| 403 | `FORBIDDEN` | Accounts with this role may not do this. |
| 403 | `PROVIDER_NOT_APPROVED` | The provider profile is pending or rejected. |
| 403 | `PROVIDER_SUSPENDED` | An admin suspended this provider. |
| 404 | `NOT_FOUND` | It does not exist, or it belongs to somebody else. |
| 405 | `METHOD_NOT_ALLOWED` | This address does not support this method. |
| 409 | `ACCOUNT_SUSPENDED` | The provider's account is suspended. Reactivate it first. |
| 409 | `CANCELLATION_PENALTY_CHANGED` | Cancelling costs another amount than the one confirmed. `details` has the present one. |
| 409 | `CANCELLATION_POLICY_CHANGED` | The tour has another cancellation policy now. `details.cancellation_terms` has it. |
| 409 | `CANCELLATION_POLICY_INACTIVE` | The policy is switched off, or it is the default, which has to stay on. |
| 409 | `CANCELLATION_WINDOW_CLOSED` | The tour has started, so it is too late. |
| 409 | `CANNOT_CHANGE_OWN_STATUS` | Admins cannot suspend or reactivate themselves. |
| 409 | `CAPACITY_BELOW_RESERVED` | More places than that are already reserved. |
| 409 | `EMAIL_ALREADY_REGISTERED` | There is already an account with this email. |
| 409 | `IDEMPOTENCY_CONFLICT` | The key was already used for a different request. |
| 409 | `INSUFFICIENT_CAPACITY` | The tour date does not have enough places left. |
| 409 | `INVALID_STATE_TRANSITION` | The current status does not allow this action. |
| 409 | `MEDIA_ALREADY_ATTACHED` | The file is already in use. |
| 409 | `MEDIA_NOT_READY` | The file is not processed yet. Wait for status `ready`. |
| 409 | `MEDIA_NOT_UPLOADED` | Complete was called before the file arrived. |
| 409 | `MEDIA_QUOTA_EXCEEDED` | The owner has no storage left for this kind of upload. |
| 409 | `MEDIA_STORAGE_FULL` | The storage for all uploads is nearly full. |
| 409 | `NAME_TAKEN` | Another category or cancellation policy has this name. |
| 409 | `NOTHING_TO_REFUND` | Nothing was paid, or all of it went back already. |
| 409 | `NOTHING_TO_RETRY` | The notification has no failed email to send again. |
| 409 | `PAYMENT_DEADLINE_PASSED` | The time to pay this booking is over. |
| 409 | `PAYMENT_NOT_DUE` | The booking isn't waiting for a payment, or is paid already. |
| 409 | `PAYMENT_STARTING` | Another tab is preparing the payment page. Try again shortly. |
| 409 | `PAYMENT_UNAVAILABLE` | Paying online isn't possible right now: it is off, there is no exchange rate, or the payment company doesn't answer. |
| 409 | `PAYOUT_ACCOUNT_NOT_READY` | The provider has no bank account yet, or it changed less than 3 days ago. |
| 409 | `PAYOUT_CHANGED` | Its bookings, their amounts or the bank account changed. Look at the payout again. |
| 409 | `PAYOUT_DETAILS_UNAVAILABLE` | Bank details can't be saved or read: PAYOUT_DETAILS_KEY is missing or another one. |
| 409 | `PAYOUT_NOTHING_READY` | The provider has nothing that can be paid out. |
| 409 | `PROVIDER_NOT_APPROVED` | The provider of this tour is not approved. |
| 409 | `REFUND_LEFT_CHANGED` | Another refund was made after the admin opened the payment. |
| 409 | `REFUND_NOT_STUCK` | The refund doesn't need an admin's decision any more. |
| 409 | `REFUND_MAY_ARRIVE` | The last try got no answer. Wait until `details.until`. |
| 409 | `REVIEW_ALREADY_EXISTS` | The traveler has reviewed this tour already. |
| 409 | `REVIEW_NOT_ALLOWED` | Only completed bookings can be reviewed. |
| 409 | `SLUG_TAKEN` | Another item has this slug. |
| 409 | `SUGGESTION_OUTDATED` | The price suggestion was used or ended, or is another one now. |
| 409 | `TOO_MANY_IMAGES` | The tour has as many images as it may have. |
| 409 | `TOO_MANY_OPEN_REQUESTS` | The traveler has as many open requests as allowed. |
| 409 | `TOUR_CHANGED` | The tour was submitted again after the admin opened it. |
| 409 | `TOUR_DATE_EXISTS` | The tour already has this date. |
| 409 | `DATE_HAS_BOOKINGS` | Dates with open bookings keep their time. Ask an admin. |
| 409 | `TOUR_DATE_PASSED` | The tour date has already started. |
| 409 | `DATE_ALREADY_REQUESTED` | The traveler has an open request: `details.booking_id`. |
| 409 | `PRICE_CHANGED` | The tour date has the price in `details` now. |
| 409 | `TOUR_NOT_ENDED` | This can be done once the tour has ended. |
| 409 | `TOUR_NOT_STARTED` | This can be done once the tour has started. |
| 409 | `COMPLETION_HELD` | The traveler reported a problem: our team decides. |
| 409 | `PROBLEM_WINDOW_CLOSED` | It is too late to report a problem with this booking. |
| 409 | `REVIEW_EXISTS_FOR_BOOKING` | A reviewed booking can't become a no-show. |
| 409 | `TOUR_TIME_ZONE_MISSING` | Set the tour's time zone before adding dates. |
| 409 | `TOUR_DATE_UNAVAILABLE` | The tour date is closed, cancelled or in the past. |
| 409 | `TOUR_NOT_DELETABLE` | Only draft tours can be deleted. |
| 409 | `TOUR_NOT_EDITABLE` | The tour cannot be edited in its current status. |
| 409 | `TOO_MANY_TOURS` | The provider has the most tours that are allowed. |
| 409 | `TOUR_NOT_PUBLISHED` | Only published tours can be featured. |
| 413 | `MEDIA_TOO_LARGE` | The file is larger than this kind of upload takes. |
| 413 | `PAYLOAD_TOO_LARGE` | The body is over 1 MB, the image over 5 MB or the file over 10 MB. |
| 415 | `MEDIA_TYPE_NOT_ALLOWED` | This kind of upload does not take this file type. |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | The body is not JSON, or the image is not a JPEG, PNG or WebP file. |
| 422 | `DATE_IN_PAST` | A tour date must start in the future. |
| 422 | `DATE_TOO_FAR` | A tour date can be at most two years ahead. |
| 422 | `GROUP_TOO_LARGE` | The tour does not take groups of this size. |
| 422 | `IMAGE_TOO_LARGE` | The image has too many pixels. |
| 422 | `INVALID_CATEGORY` | The category does not exist or is inactive. |
| 422 | `INVALID_CURSOR` | The cursor is damaged or belongs to another sort order. |
| 422 | `INVALID_DESTINATION` | The destination does not exist or is inactive. |
| 422 | `INVALID_IMAGE_ORDER` | The list must name every image of the tour once. |
| 422 | `INVALID_RESET_TOKEN` | The reset code is wrong, used or expired. |
| 422 | `INVALID_SLUG` | No slug can be made from this name. Send one. |
| 422 | `INVALID_TIME_ZONE` | Not a time zone we know. Use an IANA name. |
| 422 | `MEDIA_SIZE_MISMATCH` | The file that arrived is not the announced size. |
| 422 | `MEDIA_WRONG_PURPOSE` | No such upload purpose, or the file is for another. |
| 422 | `PAYOUT_REASON_REQUIRED` | A receipt can only be cancelled with a reason for it. |
| 422 | `PAYOUT_WAIT_TOO_SHORT` | With real payments, payouts wait at least 14 days. |
| 422 | `PHONE_REQUIRED` | A phone number is needed to pay online. |
| 422 | `PREFERENCE_LOCKED` | Emails of this category cannot be turned on or off. |
| 422 | `TEMPLATE_DATA_INVALID` | `data` does not fit the notification type. `details.missing` lists absent variables, or `details.part` names the text that could not be written. |
| 422 | `TIME_NOT_IN_ZONE` | That start time doesn't exist that day (clocks go forward). |
| 422 | `REFUND_TOO_LARGE` | The refund is more than what is left of the payment. |
| 422 | `TOUR_INCOMPLETE` | Required fields are missing. `details.missing` lists them. |
| 422 | `TRANSFER_DATE_INVALID` | The transfer is in the future, or more than 60 days ago. |
| 422 | `UNKNOWN_TEMPLATE` | There is no notification type with this name. |
| 422 | `VALIDATION_ERROR` | Fields are missing or wrong. `details` lists them. |
| 429 | `RATE_LIMITED` | Too many requests. Wait for `Retry-After` seconds. |
| 500 | `INTERNAL_ERROR` | Something broke. Report the `request_id`. |
| 503 | `DB_UNAVAILABLE` | The database cannot be reached. |
| 503 | `SERVER_BUSY` | Too many requests at once. Try again after `Retry-After`. |
| 403 | `PASSWORD_SIGN_IN_REQUIRED` | Sign in with the password to connect Google. |
| 403 | `WRONG_PASSWORD` | The password sent to confirm this change is wrong. |
| 409 | `PASSWORD_NOT_SET` | This needs a password. Set one with the password reset. |
| 403 | `ADMIN_PASSWORD_ONLY` | Admins sign in with their password, not with Google. |
| 409 | `ACCOUNT_EXISTS_LINK_REQUIRED` | The Google account's email has an account. Sign in with its password, then connect. |
| 409 | `IDENTITY_ALREADY_LINKED` | That Google account is connected to an account. |
| 409 | `LAST_SIGN_IN_METHOD` | Google is the only way in. Set a password first. |
| 409 | `BLOCK_EXISTS` | This address or network is already blocked. |
| 409 | `TOO_MANY_BLOCKS` | The block list is full (1000 entries). |
| 422 | `BLOCK_OWN_ADDRESS` | The network holds your own address. |
| 422 | `BLOCK_TOO_WIDE` | A /0 network would block everyone. |
| 400 | `IDEMPOTENCY_KEY_REQUIRED` | This operation needs an `Idempotency-Key` header. |
| 401 | `GOOGLE_TOKEN_INVALID` | Google's sign-in token was refused. Try again. |
| 401 | `SESSION_ENDED` | This sign-in was ended (signed out elsewhere, or too old). |
| 403 | `INSUFFICIENT_SCOPE` | The API key lacks a scope this operation needs. |
| 403 | `BLOCKED` | Requests from this address are blocked for now. |
| 403 | `HUMAN_CHECK_FAILED` | The form's bot check is missing or was refused. |
| 403 | `EDGE_REQUIRED` | Call the API through the website's address. |
| 409 | `IDEMPOTENCY_IN_PROGRESS` | A request with this key is still running. Retry soon. |
| 414 | `URI_TOO_LONG` | The address is over 32 KB or has over 50 query parameters. |
| 422 | `IDEMPOTENCY_KEY_REUSED` | The key was already used for a different request. |
| 431 | `HEADERS_TOO_LARGE` | The request's headers are over 16 KB. |
| 502 | `UPSTREAM_UNAVAILABLE` | An outside service we depend on is not answering. |
| 504 | `TIMEOUT` | The request took too long and was stopped. Try again. |
| 504 | `UPSTREAM_TIMEOUT` | An outside service we depend on took too long. |
