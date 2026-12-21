import { BODY_LIMITS, MAX_BODY } from "./config";
import { refuse } from "./errors";
import type { Context } from "./types";

/** Announced sizes only: the API counts again while it reads. */
export function size(ctx: Context): Response | undefined {
  const announced = Number(ctx.request.headers.get("Content-Length") ?? 0);
  const limit = BODY_LIMITS.find(([path]) => path.test(ctx.url.pathname))?.[1] ?? MAX_BODY;
  if (announced > limit)
    return refuse(ctx, 413, "PAYLOAD_TOO_LARGE", "The request body is too large.");
  return undefined;
}
