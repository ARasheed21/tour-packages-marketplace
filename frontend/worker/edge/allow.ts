import { API_PAGES, API_PREFIX, METHODS } from "./config";
import { refuse } from "./errors";
import type { Context } from "./types";

/** Only the API's public addresses, and only methods it knows. */
export function allow(ctx: Context): Response | undefined {
  const { pathname } = ctx.url;
  if (!pathname.startsWith(API_PREFIX) && !API_PAGES.includes(pathname))
    return refuse(ctx, 404, "NOT_FOUND", "Resource not found.");
  if (!METHODS.includes(ctx.request.method))
    return refuse(ctx, 405, "METHOD_NOT_ALLOWED", "This method is not supported.", {
      Allow: METHODS.join(", "),
    });
  return undefined;
}
