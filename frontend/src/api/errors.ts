import type { components } from "./schema";

type ErrorBody = components["schemas"]["ErrorBody"];

export interface FieldProblem {
  field: string;
  reason: string;
}

/** Codes the app makes up itself, for failures that never reached the API. */
export type ClientErrorCode = "NETWORK_ERROR" | "UNEXPECTED_RESPONSE";

/** An error from the API (or from the way to it), decided on by `code`, never by `message`. */
export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly details: ErrorBody["details"];
  readonly requestId: string | null;
  readonly retryAfterSeconds: number | null;

  constructor(options: {
    code: string;
    message: string;
    status: number;
    details?: ErrorBody["details"];
    requestId?: string | null;
    retryAfterSeconds?: number | null;
  }) {
    super(options.message);
    this.name = "ApiError";
    this.code = options.code;
    this.status = options.status;
    this.details = options.details ?? null;
    this.requestId = options.requestId ?? null;
    this.retryAfterSeconds = options.retryAfterSeconds ?? null;
  }

  /** The per-field problems of a VALIDATION_ERROR, with paths like "email" or "items.0.name". */
  get fieldProblems(): FieldProblem[] {
    if (!Array.isArray(this.details)) return [];
    return this.details.filter(
      (item): item is FieldProblem =>
        typeof item === "object" &&
        item !== null &&
        typeof (item as FieldProblem).field === "string" &&
        typeof (item as FieldProblem).reason === "string",
    );
  }
}

function isErrorEnvelope(value: unknown): value is { error: ErrorBody } {
  if (typeof value !== "object" || value === null || !("error" in value)) return false;
  const inner: unknown = value.error;
  return (
    typeof inner === "object" &&
    inner !== null &&
    typeof (inner as ErrorBody).code === "string" &&
    typeof (inner as ErrorBody).message === "string"
  );
}

/** Turns whatever came back for a failed request into an ApiError. */
export function toApiError(body: unknown, response: Response): ApiError {
  const retryAfter = Number(response.headers.get("Retry-After"));
  const retryAfterSeconds = Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null;
  if (isErrorEnvelope(body)) {
    return new ApiError({
      code: body.error.code,
      message: body.error.message,
      status: response.status,
      details: body.error.details,
      requestId: body.error.request_id ?? response.headers.get("X-Request-ID"),
      retryAfterSeconds,
    });
  }
  // A proxy or a sleeping server answered, not FastAPI.
  return new ApiError({
    code: "UNEXPECTED_RESPONSE",
    message: `The server answered with status ${response.status}.`,
    status: response.status,
    requestId: response.headers.get("X-Request-ID"),
    retryAfterSeconds,
  });
}

/** Whether a second try can work: the network failed, or the hosted API is still waking up. */
export function isTemporary(error: unknown): boolean {
  return error instanceof ApiError && [0, 502, 503, 504].includes(error.status);
}

/**
 * How long to wait before each new try after a temporary failure. The hosted API sleeps when idle
 * and needs a moment to start. Pages and the session use the same waits, so they recover together.
 */
export const WAKE_UP_WAITS_MS: readonly number[] = [1000, 2000, 4000, 8000];

export function networkError(): ApiError {
  return new ApiError({
    code: "NETWORK_ERROR",
    message: "The server could not be reached.",
    status: 0,
  });
}

const MESSAGES: Record<string, string> = {
  INVALID_CREDENTIALS: "The email or password is wrong.",
  EMAIL_ALREADY_REGISTERED: "There is already an account with this email. Log in instead.",
  ACCOUNT_SUSPENDED: "This account is suspended. Contact support if you think this is a mistake.",
  INVALID_RESET_TOKEN: "This reset code is wrong, already used or expired. Ask for a new one.",
  REFRESH_TOKEN_REUSED: "For your safety you were signed out. Please log in again.",
  UNAUTHENTICATED: "Please log in to continue.",
  SESSION_ENDED: "You were signed out on this device. Please log in again.",
  GOOGLE_TOKEN_INVALID: "Signing in with Google didn't work. Please try again.",
  ACCOUNT_EXISTS_LINK_REQUIRED:
    "There is already an account with this email. Log in with your password, then connect Google under My profile.",
  IDENTITY_ALREADY_LINKED: "This Google account is already connected to an account.",
  LAST_SIGN_IN_METHOD:
    'Google is the only way into your account. Set a password first with "Forgot password".',
  PASSWORD_SIGN_IN_REQUIRED:
    "To connect Google, log out and log in with your email and password first.",
  WRONG_PASSWORD: "The password is wrong.",
  PASSWORD_NOT_SET:
    'Your account has no password yet. Log out and set one with "Forgot password" first.',
  ADMIN_PASSWORD_ONLY: "Admins log in with their email and password, not with Google.",
  INSUFFICIENT_SCOPE: "This key may not do that.",
  FORBIDDEN: "Your account can't open this page.",
  NOT_FOUND: "We couldn't find that.",
  SERVER_BUSY: "The service is busy right now. Try again in a few seconds.",
  TIMEOUT: "That took too long. Please try again.",
  BLOCKED: "Requests from your network are blocked for now. Contact support if this is a mistake.",
  HUMAN_CHECK_FAILED:
    "We couldn't check that you're a person. Turn off blockers for this page, or try another browser.",
  EDGE_REQUIRED: "Please use the website's address.",
  IDEMPOTENCY_IN_PROGRESS: "We're still working on your last try. Wait a moment.",
  IDEMPOTENCY_KEY_REUSED:
    "This was already sent with other details. Reload the page and try again.",
  // From the website's own server, mostly while the API wakes up.
  UPSTREAM_UNAVAILABLE:
    "We couldn't reach the server. It may be starting up, so try again in a few seconds.",
  UPSTREAM_TIMEOUT: "The server is slow right now. Try again in a few seconds.",
  BLOCK_EXISTS: "This address or network is already blocked.",
  BLOCK_OWN_ADDRESS: "That would block your own address.",
  BLOCK_TOO_WIDE: "That would block everyone.",
  TOO_MANY_BLOCKS: "The block list is full. Remove old entries first.",
  DB_UNAVAILABLE: "The service is starting up. Try again in a few seconds.",
  INVALID_STATE_TRANSITION: "This has changed in the meantime. Here is how it stands now.",
  CANCELLATION_WINDOW_CLOSED: "The tour has started, so this can't be cancelled any more.",
  CANCELLATION_PENALTY_CHANGED:
    "The penalty has changed since you opened this. Check the new amount before you cancel.",
  CANCELLATION_POLICY_CHANGED:
    "The cancellation policy has changed since you opened this. Read the new one before you book.",
  CANCELLATION_POLICY_INACTIVE: "This policy can't be chosen any more. Choose another one.",
  REVIEW_NOT_ALLOWED: "You can review a tour once the provider marks it as completed.",
  REVIEW_ALREADY_EXISTS: "You have already reviewed this tour.",
  PROVIDER_NOT_APPROVED: "Your business has to be approved before you can do this.",
  PROVIDER_SUSPENDED: "Your business is suspended, so nothing can be changed.",
  TOUR_CHANGED:
    "The provider has sent a new version since you opened this page. Read it again before you decide.",
  TOUR_NOT_PUBLISHED: "Only tours that are live can be featured.",
  CANNOT_CHANGE_OWN_STATUS: "You can't suspend your own account.",
  NAME_TAKEN: "There is already one with this name.",
  SLUG_TAKEN: "This web address is taken. Choose another one.",
  INVALID_SLUG: "We can't make a web address from this name. Enter one yourself.",
  TOUR_NOT_EDITABLE: "This tour can't be changed any more. Here is how it stands now.",
  TOUR_NOT_DELETABLE: "Only drafts can be deleted.",
  TOUR_INCOMPLETE: "Some details are missing. Complete the list first.",
  INVALID_CATEGORY: "This type of tour isn't offered any more. Choose another one.",
  INVALID_DESTINATION: "This destination isn't offered any more. Choose another one.",
  CAPACITY_BELOW_RESERVED: "More places than that are already taken.",
  SUGGESTION_OUTDATED: "This suggestion is out of date. Here is how it stands now.",
  TOUR_DATE_EXISTS: "This tour already has this date.",
  DATE_TOO_FAR: "Dates can be at most two years ahead. Choose an earlier day.",
  TOO_MANY_TOURS: "You have the most tours we allow. Delete a draft you don't need first.",
  DATE_IN_PAST: "This start time has passed. Choose a later day or time.",
  TOUR_DATE_PASSED: "This tour has already started, so this can't be done any more.",
  TOUR_NOT_ENDED: "You can do this once the tour has ended.",
  TOUR_NOT_STARTED: "You can do this once the tour has started.",
  DATE_HAS_BOOKINGS:
    "Travelers have already booked this. Ask our team to move it, so they are told.",
  TOUR_TIME_ZONE_MISSING: "Choose the tour's time zone first, on the tour's details.",
  INVALID_TIME_ZONE: "We don't know this time zone. Choose one from the list.",
  TIME_NOT_IN_ZONE:
    "This time doesn't exist that day, because the clocks change. Choose another time.",
  PAYLOAD_TOO_LARGE: "This is too large to send.",
  MEDIA_TOO_LARGE: "This file is too large. Photos can have up to 10 MB.",
  MEDIA_TYPE_NOT_ALLOWED: "This isn't a JPEG, PNG or WebP photo.",
  MEDIA_QUOTA_EXCEEDED:
    "You have used all your storage for photos. Remove some, and try again in an hour.",
  MEDIA_STORAGE_FULL: "Uploads aren't possible at the moment. Try again later.",
  MEDIA_SIZE_MISMATCH: "The file changed while it was sent. Try again.",
  MEDIA_NOT_UPLOADED: "The file didn't arrive. Try again.",
  MEDIA_NOT_READY: "The photo is still being processed. Try again in a moment.",
  MEDIA_ALREADY_ATTACHED: "This photo is already in use.",
  UPLOAD_REFUSED: "The storage refused the file. Try again.",
  IMAGE_TOO_LARGE: "This photo has too many pixels. Make it smaller first.",
  UNSUPPORTED_MEDIA_TYPE: "This isn't a JPEG, PNG or WebP photo.",
  NOTHING_TO_REFUND: "Nothing is left to refund.",
  REFUND_LEFT_CHANGED:
    "Another refund was made meanwhile. Look at what is left before you refund more.",
  REFUND_TOO_LARGE: "That is more than what is left.",
  REFUND_NOT_STUCK: "This refund doesn't need a decision any more. Here is how it stands now.",
  REFUND_MAY_ARRIVE:
    "The last try got no answer, so the money may still be on its way. Try again in half an hour.",
  PAYOUT_DETAILS_UNAVAILABLE: "Bank accounts can't be saved or read right now. Try again later.",
  PAYOUT_ACCOUNT_NOT_READY:
    "The provider has no bank account that can be paid now. It is missing, or newer than 3 days.",
  PAYOUT_CHANGED: "Something changed since you opened this. Look at it again before you pay.",
  PAYOUT_NOTHING_READY: "There is nothing to pay out to this provider right now.",
  PAYOUT_REASON_REQUIRED: "Write why the receipt is cancelled.",
  TRANSFER_DATE_INVALID: "The transfer can't be in the future, or more than 60 days ago.",
  PAYOUT_WAIT_TOO_SHORT: "With real payments, payouts wait at least 14 days.",
  NOTHING_TO_RETRY: "There is no failed email left to send again.",
  PREFERENCE_LOCKED: "Emails of this kind can't be turned on or off.",
  NETWORK_ERROR: "We couldn't reach the server. Check your connection and try again.",
  VALIDATION_ERROR: "Some fields need attention.",
};

/** A message for people. Unknown failures carry the request ID so they can be found in the logs. */
export function errorMessage(error: unknown): string {
  if (!(error instanceof ApiError)) return "Something went wrong. Please try again.";
  if (error.code === "RATE_LIMITED") {
    return error.retryAfterSeconds
      ? `Too many attempts. Try again in ${error.retryAfterSeconds} seconds.`
      : "Too many attempts. Try again in a minute.";
  }
  const known = MESSAGES[error.code];
  if (known) return known;
  // A gateway answered instead of the API: the API is off (on a PC) or still waking up (hosted).
  if (error.code === "UNEXPECTED_RESPONSE" && [502, 503, 504].includes(error.status)) {
    return "We couldn't reach the server. It may be starting up, so try again in a few seconds.";
  }
  if (error.status >= 500 || error.code === "UNEXPECTED_RESPONSE") {
    return error.requestId
      ? `Something went wrong on our side. Reference: ${error.requestId}`
      : "Something went wrong on our side. Please try again.";
  }
  return error.message;
}
