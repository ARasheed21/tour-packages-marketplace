/** What this website's edge knows about its API. Another project changes only this file. */

/** Below this is the API; these pages of the API are passed on too. Nothing else is. */
export const API_PREFIX = "/api/";
export const API_PAGES: readonly string[] = ["/docs", "/openapi.json"];
/** Has the stricter rate limit. Its answers are never cached. */
export const AUTH_PREFIX = "/api/v1/auth/";
/**
 * The payment company's messages. They are signed, and a lost one costs a traveler their booking,
 * so floods and blocked networks don't stop them here. The API checks the signature.
 */
export const CALLBACK_PATH = "/api/v1/payments/callbacks/paymob";
/** Where the API says which networks are blocked. */
export const EDGE_CONFIG_PATH = "/internal/edge-config";

export const METHODS: readonly string[] = [
  "GET",
  "HEAD",
  "POST",
  "PUT",
  "PATCH",
  "DELETE",
  "OPTIONS",
];

const MB = 1_048_576;
export const MAX_BODY = MB;
/** Bigger limits for some addresses, the same as in the API (app/integrations/gateway.py). */
export const BODY_LIMITS: readonly [RegExp, number][] = [
  [/^\/api\/v1\/media\/[^/]+\/content$/, 10 * MB + 65_536],
  [/^\/api\/v1\/payments\/callbacks\/paymob$/, 65_536],
];

export const TIMEOUT_MS = 30_000;
export const RETRY_AFTER_MS = 500;
export const BLOCKS_TTL_MS = 60_000;
/** How much longer than the API said a public answer is given while a new one is fetched. */
export const STALE_MS = 24 * 60 * 60_000;
