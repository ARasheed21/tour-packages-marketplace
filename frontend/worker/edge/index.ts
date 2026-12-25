import { allow } from "./allow";
import { BlockList } from "./blocks";
import { AnswerCache, type SharedCache } from "./cache";
import { refuse } from "./errors";
import { fromWorker, requestId } from "./headers";
import { limits } from "./limits";
import { log } from "./log";
import { size } from "./size";
import type { Background, Context, Env } from "./types";
import { upstream } from "./upstream";

/** The steps in order. What they remember lives as long as this edge. */
export function createEdge(shared?: () => SharedCache | undefined) {
  const blocks = new BlockList();
  const cache = new AnswerCache(shared);

  async function answer(ctx: Context): Promise<Response> {
    const refused = allow(ctx) ?? blocks.check(ctx) ?? size(ctx) ?? (await limits(ctx));
    if (refused) return refused;
    const kept = await cache.get(ctx, askApi);
    return kept ?? cache.keep(ctx, await askApi(ctx));
  }

  function askApi(ctx: Context): Promise<Response> {
    blocks.refreshBehind(ctx);
    return upstream(ctx);
  }

  return async function edge(
    request: Request,
    env: Env,
    background: Background,
  ): Promise<Response> {
    const startedAt = Date.now();
    const ctx: Context = {
      request,
      url: new URL(request.url),
      env,
      background,
      requestId: requestId(request),
      address: fromWorker(request) ? null : request.headers.get("CF-Connecting-IP"),
      notes: {},
    };
    let response: Response;
    try {
      response = await answer(ctx);
    } catch (error) {
      console.error("The edge failed.", error);
      response = refuse(ctx, 502, "UPSTREAM_UNAVAILABLE", "Something went wrong. Try again.");
    }
    log(ctx, response, startedAt);
    return response;
  };
}
