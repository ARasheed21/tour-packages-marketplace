import { RETRY_AFTER_MS, TIMEOUT_MS } from "./config";
import { refuse } from "./errors";
import { headersForApi } from "./headers";
import type { Context } from "./types";

/**
 * A 502, 503 or 504 of the hosting platform, such as while the server wakes up. The API's own
 * answers carry a request id: when it says it is busy, asking again at once would not help it.
 */
function isPlatformError(response: Response): boolean {
  return [502, 503, 504].includes(response.status) && !response.headers.has("X-Request-ID");
}

/** Asks the API, within a time limit. A read is tried once more when nobody answered. */
export async function upstream(ctx: Context): Promise<Response> {
  const { request, url, env } = ctx;
  const target = env.API_ORIGIN + url.pathname + url.search;
  const safe = request.method === "GET" || request.method === "HEAD";
  const signal = AbortSignal.timeout(TIMEOUT_MS); // for both tries together

  const ask = () => {
    const outgoing = new Request(target, request);
    return fetch(new Request(outgoing, { headers: headersForApi(ctx) }), {
      redirect: "manual",
      signal,
    });
  };

  for (let last = !safe; ; last = true) {
    try {
      const response = await ask();
      if (!isPlatformError(response)) return response;
      await response.body?.cancel();
      if (last) break;
    } catch (error) {
      if (signal.aborted)
        return refuse(ctx, 504, "UPSTREAM_TIMEOUT", "The server took too long. Try again.");
      if (last) {
        console.error("The API could not be reached.", String(error));
        break;
      }
    }
    ctx.notes.retried = true;
    await new Promise((resolve) => setTimeout(resolve, RETRY_AFTER_MS));
  }
  return refuse(ctx, 502, "UPSTREAM_UNAVAILABLE", "The server is not answering. Try again soon.");
}
