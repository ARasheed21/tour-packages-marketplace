import type { Context, Env } from "./types";

const VALID_ID = /^[A-Za-z0-9._-]{1,64}$/;

/** The visitor's own id if it is a proper one, else a new one. One id covers every log. */
export function requestId(request: Request): string {
  const sent = request.headers.get("X-Request-ID");
  return sent && VALID_ID.test(sent) ? sent : `req_${crypto.randomUUID().replaceAll("-", "")}`;
}

/**
 * Cloudflare adds this header to every call that a Worker makes. Such a call can carry an address
 * its Worker chose, so its `CF-Connecting-IP` says nothing about who is there.
 */
export function fromWorker(request: Request): boolean {
  return request.headers.has("CF-Worker");
}

export function edgeSecret(env: Env): string | undefined {
  return env.EDGE_SECRET || env.PROXY_SECRET || undefined;
}

/** Headers the API believes, so a visitor may not send them. */
function isTrusted(name: string): boolean {
  return (
    ["x-visitor-ip", "x-proxy-secret", "x-real-ip", "forwarded"].includes(name) ||
    name.startsWith("x-edge-") ||
    name.startsWith("x-forwarded-")
  );
}

/** The visitor's headers without the trusted ones, and with ours. */
export function headersForApi({ request, env, address, requestId }: Context): Headers {
  const headers = new Headers(request.headers);
  for (const name of [...headers.keys()]) if (isTrusted(name)) headers.delete(name);
  const secret = edgeSecret(env);
  if (secret) {
    headers.set("X-Proxy-Secret", secret);
    if (address) headers.set("X-Visitor-IP", address);
  } else {
    console.warn("EDGE_SECRET is not set: all visitors share one rate limit.");
  }
  headers.set("X-Request-ID", requestId);
  const colo = coloOf(request);
  if (colo) headers.set("X-Edge-Colo", colo);
  const country = countryOf(request);
  if (country) headers.set("X-Edge-Country", country);
  return headers;
}

/** Where Cloudflare thinks the visitor is, such as "EG". It says "XX" or "T1" when it can't. */
function countryOf(request: Request): string | undefined {
  const country = (request as { cf?: { country?: unknown } }).cf?.country;
  return typeof country === "string" && /^[A-Z]{2}$/.test(country) && country !== "XX"
    ? country
    : undefined;
}

/** Cloudflare's location that answers, such as "FRA". */
export function coloOf(request: Request): string | undefined {
  const colo = (request as { cf?: { colo?: unknown } }).cf?.colo;
  return typeof colo === "string" ? colo : undefined;
}
