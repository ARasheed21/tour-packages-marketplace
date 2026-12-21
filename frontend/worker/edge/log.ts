import { API_PREFIX } from "./config";
import { coloOf } from "./headers";
import type { Context } from "./types";

/** "tours" for /api/v1/tours/…: enough to see what is asked for, without anybody's ids. */
function group(pathname: string): string {
  if (!pathname.startsWith(API_PREFIX)) return pathname;
  return (
    pathname
      .split("/")[3]
      ?.replace(/[^a-z-]/g, "")
      .slice(0, 30) ?? ""
  );
}

/** One line per request. Never the address, the query, headers or bodies. */
export function log(ctx: Context, response: Response, startedAt: number): void {
  console.log(
    JSON.stringify({
      event: "edge_request",
      request_id: ctx.requestId,
      method: ctx.request.method,
      route: group(ctx.url.pathname),
      status: response.status,
      ms: Date.now() - startedAt,
      colo: coloOf(ctx.request),
      cache: ctx.notes.cache,
      refused: ctx.notes.refused,
      retried: ctx.notes.retried,
    }),
  );
}
