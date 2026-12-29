import createClient from "openapi-fetch";

import { REFRESH_PATH, refreshSession } from "@/auth/session";
import { getAccessToken } from "@/auth/token";
import { rememberAnswer } from "@/lib/crash-reports";

import { ApiError, networkError, toApiError } from "./errors";
import { noticeOldAnswer } from "./old-answers";
import type { paths } from "./schema";

/** Requests that must never trigger a refresh-and-retry: they are how a session starts or ends. */
const NO_RETRY = [REFRESH_PATH, "/api/v1/auth/login", "/api/v1/auth/logout"];

async function send(request: Request): Promise<Response> {
  try {
    const response = await fetch(request);
    noticeOldAnswer(response);
    rememberAnswer(response);
    return response;
  } catch {
    throw networkError();
  }
}

async function isExpiredToken(response: Response): Promise<boolean> {
  if (response.status !== 401) return false;
  const body: unknown = await response
    .clone()
    .json()
    .catch(() => null);
  const code = (body as { error?: { code?: unknown } } | null)?.error?.code;
  // SESSION_ENDED: the refresh fails too, and that signs this tab out.
  return code === "TOKEN_EXPIRED" || code === "UNAUTHENTICATED" || code === "SESSION_ENDED";
}

/** Adds the access token, and on an expired one refreshes once and repeats the request. */
async function authFetch(input: Request): Promise<Response> {
  const retry = input.clone();
  const token = getAccessToken();
  if (token) input.headers.set("Authorization", `Bearer ${token}`);
  const response = await send(input);

  const path = new URL(input.url).pathname;
  if (!token || NO_RETRY.includes(path) || !(await isExpiredToken(response))) return response;

  const fresh = await refreshSession();
  if (!fresh) return response;
  retry.headers.set("Authorization", `Bearer ${fresh.access_token}`);
  return send(retry);
}

export const api = createClient<paths>({
  baseUrl: typeof window === "undefined" ? "" : window.location.origin,
  credentials: "same-origin",
  fetch: authFetch,
});

/** Returns the data of a call, or throws an ApiError that callers can decide on by `code`. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await call;
  if (!response.ok) throw toApiError(error, response);
  return data as T;
}

export { ApiError };
