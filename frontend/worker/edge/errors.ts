import type { Context } from "./types";

/** An answer of the edge itself, in the API's error envelope. */
export function refuse(
  ctx: Context,
  status: number,
  code: string,
  message: string,
  headers: Record<string, string> = {},
): Response {
  ctx.notes.refused = code;
  return Response.json(
    { error: { code, message, details: null, request_id: ctx.requestId } },
    { status, headers: { "Cache-Control": "no-store", "X-Request-ID": ctx.requestId, ...headers } },
  );
}
