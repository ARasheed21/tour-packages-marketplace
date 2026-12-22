import { limitKey } from "./address";
import { AUTH_PREFIX, CALLBACK_PATH } from "./config";
import { refuse } from "./errors";
import type { Context, RateLimit } from "./types";

async function over(limiter: RateLimit | undefined, key: string): Promise<boolean> {
  if (!limiter) return false;
  try {
    return !(await limiter.limit({ key })).success;
  } catch (error) {
    console.warn("The rate limiter failed, so the request passes.", String(error));
    return false;
  }
}

/** Stops floods before they reach the API, whose own limits are lower and exact. */
export async function limits(ctx: Context): Promise<Response | undefined> {
  const { env, address, url } = ctx;
  if (!address || env.EDGE_LIMITS === "off" || url.pathname === CALLBACK_PATH) return undefined;
  const key = limitKey(address);
  if (
    (await over(env.EDGE_GENERAL, key)) ||
    (url.pathname.startsWith(AUTH_PREFIX) && (await over(env.EDGE_AUTH, key)))
  )
    return refuse(ctx, 429, "RATE_LIMITED", "Too many requests. Please try again later.", {
      "Retry-After": "60",
    });
  return undefined;
}
