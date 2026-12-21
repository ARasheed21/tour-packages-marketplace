import { API_PREFIX, AUTH_PREFIX } from "./config";
import type { Context } from "./types";

/** They belong to one request, not to the answer. */
const PER_REQUEST = [
  "X-Request-ID",
  "Server-Timing",
  "RateLimit",
  "RateLimit-Policy",
  "X-Edge-Cache",
];

/** The part of Cloudflare's Cache API that is used. */
export interface SharedCache {
  match(key: string): Promise<Response | undefined>;
  put(key: string, response: Response): Promise<void>;
}

interface Kept {
  until: number;
  headers: [string, string][];
  body: ArrayBuffer;
}

const MAX_ENTRIES = 200;
const MAX_BODY = 256 * 1024; // one answer; 200 of them stay well below an isolate's 128 MB

/** Seconds the API lets a shared cache keep this answer. 0: not at all. */
function sharedSeconds(response: Response): number {
  const control = response.headers.get("Cache-Control") ?? "";
  if (response.status !== 200 || response.headers.has("Set-Cookie")) return 0;
  if (!/\bpublic\b/.test(control) || /\b(private|no-store)\b/.test(control)) return 0;
  return Number(/\bs-maxage=(\d+)/.exec(control)?.[1] ?? 0);
}

/** Only what an anonymous visitor asks for. */
function mayBeCached({ request, url }: Context): boolean {
  return (
    request.method === "GET" &&
    url.pathname.startsWith(API_PREFIX) &&
    !url.pathname.startsWith(AUTH_PREFIX) &&
    !request.headers.has("Authorization") &&
    !request.headers.has("X-API-Key")
  );
}

/**
 * Keeps the public answers the API allows to be kept (`s-maxage`), so that visitors who look
 * around do not wake the server for each page. Two places: Cloudflare's cache of this location,
 * and this isolate's memory, because Cloudflare does not promise the first on workers.dev.
 */
export class AnswerCache {
  private readonly memory = new Map<string, Kept>();
  private readonly shared: () => SharedCache | undefined;

  constructor(shared: () => SharedCache | undefined = cloudflareCache) {
    this.shared = shared;
  }

  async get(ctx: Context): Promise<Response | undefined> {
    if (!mayBeCached(ctx)) return undefined;
    const kept = this.memory.get(ctx.url.href);
    if (kept && kept.until > Date.now()) return hit(ctx, kept.body, new Headers(kept.headers));
    if (kept) this.memory.delete(ctx.url.href);
    const found = await this.shared()
      ?.match(ctx.url.href)
      .catch(() => undefined);
    return found && hit(ctx, found.body, new Headers(found.headers));
  }

  /** Returns the answer for the visitor, and keeps a copy behind their back if that is allowed. */
  keep(ctx: Context, response: Response): Response {
    if (!mayBeCached(ctx)) return response;
    const seconds = sharedSeconds(response);
    if (!seconds) return response;
    ctx.notes.cache = "MISS";
    ctx.background.waitUntil(this.store(ctx.url.href, response.clone(), seconds));
    const answer = new Response(response.body, response);
    answer.headers.set("X-Edge-Cache", "MISS");
    return answer;
  }

  private async store(key: string, response: Response, seconds: number): Promise<void> {
    try {
      const until = Date.now() + seconds * 1000;
      const headers = new Headers(response.headers);
      for (const name of PER_REQUEST) headers.delete(name);
      const body = await response.arrayBuffer();
      if (body.byteLength > MAX_BODY) return;
      this.memory.delete(key);
      this.memory.set(key, { until, headers: [...headers], body });
      for (const oldest of this.memory.keys()) {
        if (this.memory.size <= MAX_ENTRIES) break;
        this.memory.delete(oldest);
      }
      await this.shared()?.put(key, new Response(body, { headers }));
    } catch (error) {
      console.warn("An answer could not be kept.", String(error));
    }
  }
}

function hit(ctx: Context, body: BodyInit | null, headers: Headers): Response {
  ctx.notes.cache = "HIT";
  headers.set("X-Request-ID", ctx.requestId);
  headers.set("X-Edge-Cache", "HIT");
  return new Response(body, { headers });
}

function cloudflareCache(): SharedCache | undefined {
  return (globalThis as { caches?: { default?: SharedCache } }).caches?.default;
}
