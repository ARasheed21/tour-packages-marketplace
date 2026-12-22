import { contains, type Network, parseAddress, parseNetwork } from "./address";
import { BLOCKS_TTL_MS, CALLBACK_PATH, EDGE_CONFIG_PATH } from "./config";
import { refuse } from "./errors";
import { edgeSecret } from "./headers";
import type { Context, Env } from "./types";

/**
 * The API's block list, kept in this isolate for a minute. It never holds a visitor up: a request
 * uses the last copy and fetches a new one behind its back, and only when it goes on to the API
 * anyway, so an answer from the cache does not wake the sleeping server. Until there is a copy,
 * and while the API is down, everybody passes. The API checks its own list again.
 */
export class BlockList {
  private networks: Network[] = [];
  private etag: string | null = null;
  private askedAt = -Infinity;

  check(ctx: Context): Response | undefined {
    if (ctx.url.pathname === CALLBACK_PATH) return undefined;
    const address = ctx.address ? parseAddress(ctx.address) : null;
    if (address && this.networks.some((network) => contains(network, address)))
      return refuse(ctx, 403, "BLOCKED", "Requests from here are blocked.");
    return undefined;
  }

  /** Call when a request goes on to the API. */
  refreshBehind({ env, background }: Context): void {
    if (Date.now() - this.askedAt < BLOCKS_TTL_MS || !edgeSecret(env)) return;
    this.askedAt = Date.now(); // also when it fails: try again in a minute, not at once
    background.waitUntil(this.refresh(env));
  }

  private async refresh(env: Env): Promise<void> {
    try {
      const headers = new Headers({ "X-Proxy-Secret": edgeSecret(env) ?? "" });
      if (this.etag) headers.set("If-None-Match", this.etag);
      const response = await fetch(env.API_ORIGIN + EDGE_CONFIG_PATH, {
        headers,
        redirect: "manual",
        signal: AbortSignal.timeout(10_000),
      });
      if (response.status === 304) return;
      if (!response.ok) throw new Error(`status ${response.status}`);
      const { blocks } = (await response.json()) as { blocks: string[] };
      this.networks = blocks.map(parseNetwork).filter((network) => network !== null);
      this.etag = response.headers.get("ETag");
    } catch (error) {
      console.warn("The block list could not be read; the last one stays.", String(error));
    }
  }
}
