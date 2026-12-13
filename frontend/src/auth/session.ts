import { isTemporary, networkError, toApiError, WAKE_UP_WAITS_MS } from "@/api/errors";
import type { components } from "@/api/schema";

import { setAccessToken } from "./token";

export type User = components["schemas"]["UserOut"];
type TokenResponse = components["schemas"]["TokenResponse"];

export const REFRESH_PATH = "/api/v1/auth/refresh";
const LOCK_NAME = "tpm-auth-refresh";

type Listener = (user: User | null) => void;
const listeners = new Set<Listener>();

/** Tells the app who is signed in now, whoever found out (a refresh, a login, a 401). */
export function onSessionChange(listener: Listener): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function publishSession(token: TokenResponse | null): void {
  setAccessToken(token?.access_token ?? null);
  for (const listener of listeners) listener(token?.user ?? null);
}

async function requestRefresh(): Promise<TokenResponse | null> {
  let response: Response;
  try {
    response = await fetch(`${window.location.origin}${REFRESH_PATH}`, {
      method: "POST",
      credentials: "same-origin",
    });
  } catch {
    throw networkError();
  }
  if (response.ok) return (await response.json()) as TokenResponse;
  // 401: no cookie, an expired one, or a reused one. 403: the account is suspended.
  if (response.status === 401 || response.status === 403) return null;
  throw toApiError(await response.json().catch(() => null), response);
}

let inFlight: Promise<TokenResponse | null> | null = null;

/**
 * Gets a new access token with the refresh cookie and publishes the result.
 *
 * The API rotates the cookie on each use and treats an old one as stolen after a few seconds, so
 * concurrent callers share one request, and tabs take turns through a Web Lock.
 */
export function refreshSession(): Promise<TokenResponse | null> {
  if (inFlight) return inFlight;
  const run = async () => {
    const token =
      typeof navigator !== "undefined" && "locks" in navigator
        ? await navigator.locks.request(LOCK_NAME, requestRefresh)
        : await requestRefresh();
    publishSession(token);
    return token;
  };
  inFlight = run().finally(() => {
    inFlight = null;
  });
  return inFlight;
}

function pause(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * The first refresh after a page load. The hosted API sleeps when idle and may answer 502 while it
 * starts, so this waits and asks again before the person is shown as signed out.
 */
export async function restoreSession(
  waitsMs: readonly number[] = WAKE_UP_WAITS_MS,
): Promise<TokenResponse | null> {
  for (const wait of waitsMs) {
    try {
      return await refreshSession();
    } catch (error) {
      if (!isTemporary(error)) throw error;
      await pause(wait);
    }
  }
  return refreshSession();
}

/**
 * For when the API stayed away longer than that. Not being able to ask doesn't mean signed out, so
 * this keeps asking for a few minutes, until it gets an answer or the person has signed in.
 */
export async function askAgainLater(
  isSettled: () => boolean,
  waitsMs: readonly number[] = [10_000, 20_000, 30_000, 60_000, 120_000],
): Promise<void> {
  for (const wait of waitsMs) {
    await pause(wait);
    if (isSettled()) return;
    try {
      await refreshSession();
      return;
    } catch (error) {
      if (!isTemporary(error)) return;
    }
  }
}
