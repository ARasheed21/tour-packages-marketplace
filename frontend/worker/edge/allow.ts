import { API_PAGES, API_PREFIX, CALLBACK_PATH, METHODS } from "./config";
import { refuse } from "./errors";
import { fromWorker } from "./headers";
import type { Context } from "./types";

/** Only the API's public addresses, only methods it knows, and only visitors, not other Workers. */
export function allow(ctx: Context): Response | undefined {
  const { pathname } = ctx.url;
  if (!pathname.startsWith(API_PREFIX) && !API_PAGES.includes(pathname))
    return refuse(ctx, 404, "NOT_FOUND", "Resource not found.");
  if (!METHODS.includes(ctx.request.method))
    return refuse(ctx, 405, "METHOD_NOT_ALLOWED", "This method is not supported.", {
      Allow: METHODS.join(", "),
    });
  if (fromWorker(ctx.request) && pathname !== CALLBACK_PATH)
    return refuse(ctx, 403, "FORBIDDEN", "Calls from another Worker are not accepted.");
  return undefined;
}
