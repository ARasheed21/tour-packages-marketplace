import { API_PREFIX, AUTH_PREFIX, STALE_MS, TIMEOUT_MS } from "./config";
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
  delete(key: string): Promise<boolean>;
}

interface Kept {
  /** Until then the answer is as good as the API's own. For STALE_MS more it is better than none. */
  freshUntil: number;
  headers: Headers;
  body: ArrayBuffer | ReadableStream | null;
}

/** On copies in Cloudflare's cache, whose own Cache-Control says how long Cloudflare keeps them. */
const FRESH_UNTIL = "X-Kept-Fresh-Until";
const API_CONTROL = "X-Kept-Cache-Control";

const MAX_ENTRIES = 200;
/** Cloudflare can stop work behind a visitor's back without a word. After this, ask again. */
const REFRESH_LOST_MS = 2 * TIMEOUT_MS;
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
 * around do not wake the server for each page. After that time an answer is still given for up to
 * a day while a new one is fetched, so that nobody waits for the sleeping server to wake up. Two
 * places: Cloudflare's cache of this location, and this isolate's memory, because Cloudflare does
 * not promise the first on workers.dev.
 */
export class AnswerCache {
  private readonly memory = new Map<string, Kept & { body: ArrayBuffer }>();
  /** When a new answer was asked for, so that many visitors cause one request. */
  private readonly refreshing = new Map<string, number>();
  private readonly shared: () => SharedCache | undefined;

  constructor(shared: () => SharedCache | undefined = cloudflareCache) {
    this.shared = shared;
  }

  /** The kept answer, if there is one. `ask` gets a new one from the API when it is old. */
  async get(ctx: Context, ask: (ctx: Context) => Promise<Response>): Promise<Response | undefined> {
    if (!mayBeCached(ctx)) return undefined;
    const kept = await this.find(ctx.url.href);
    if (!kept) return undefined;
    const fresh = kept.freshUntil > Date.now();
    if (!fresh) this.refreshBehind(ctx, ask);
    ctx.notes.cache = fresh ? "HIT" : "STALE";
    const headers = new Headers(kept.headers);
    headers.set("X-Request-ID", ctx.requestId);
    headers.set("X-Edge-Cache", ctx.notes.cache);
    return new Response(kept.body, { headers });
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

  /** The newest copy that is not too old. */
  private async find(key: string): Promise<Kept | undefined> {
    const own = this.memory.get(key);
    if (own && own.freshUntil > Date.now()) return own;
    const found = await this.shared()
      ?.match(key)
      .catch(() => undefined);
    const other = found && unpack(found);
    const newest = other && other.freshUntil > (own?.freshUntil ?? 0) ? other : own;
    if (newest && newest.freshUntil + STALE_MS > Date.now()) return newest;
    this.memory.delete(key);
    return undefined;
  }

  private refreshBehind(ctx: Context, ask: (ctx: Context) => Promise<Response>): void {
    const key = ctx.url.href;
    if (Date.now() - (this.refreshing.get(key) ?? -Infinity) < REFRESH_LOST_MS) return;
    if (this.refreshing.size >= MAX_ENTRIES) this.refreshing.clear();
    this.refreshing.set(key, Date.now());
    // A request of its own: the visitor's may say "only if it changed", or end when they leave.
    const request = new Request(key, { headers: { Accept: "application/json" } });
    ctx.background.waitUntil(this.refresh(key, () => ask({ ...ctx, request, notes: {} })));
  }

  private async refresh(key: string, ask: () => Promise<Response>): Promise<void> {
    try {
      const response = await ask();
      const seconds = sharedSeconds(response);
      if (seconds) return await this.store(key, response, seconds);
      await response.body?.cancel();
      if (isNoLongerTrue(response)) await this.drop(key);
    } catch (error) {
      console.warn("A kept answer could not be renewed.", String(error));
    } finally {
      this.refreshing.delete(key);
    }
  }

  private async drop(key: string): Promise<void> {
    this.memory.delete(key);
    await this.shared()?.delete(key);
  }

  private async store(key: string, response: Response, seconds: number): Promise<void> {
    try {
      const freshUntil = Date.now() + seconds * 1000;
      const headers = new Headers(response.headers);
      for (const name of PER_REQUEST) headers.delete(name);
      const body = await response.arrayBuffer();
      if (body.byteLength > MAX_BODY) return await this.drop(key);
      this.memory.delete(key);
      this.memory.set(key, { freshUntil, headers, body });
      for (const oldest of this.memory.keys()) {
        if (this.memory.size <= MAX_ENTRIES) break;
        this.memory.delete(oldest);
      }
      await this.shared()?.put(key, pack({ freshUntil, headers, body }, seconds));
    } catch (error) {
      console.warn("An answer could not be kept.", String(error));
    }
  }
}

/**
 * Only the API itself (its answers carry a request id) can say that something is gone or no longer
 * public. Trouble passes, a refusal is about one visitor, and the host of an API that is down may
 * say 404 too: the old answer stays.
 */
function isNoLongerTrue(response: Response): boolean {
  if (response.status === 200) return true;
  return [404, 410].includes(response.status) && response.headers.has("X-Request-ID");
}

/** Cloudflare's cache drops a copy when its Cache-Control says so, so it gets the longer time. */
function pack({ freshUntil, headers, body }: Kept, seconds: number): Response {
  const packed = new Headers(headers);
  packed.set(FRESH_UNTIL, String(freshUntil));
  packed.set(API_CONTROL, headers.get("Cache-Control") ?? "");
  packed.set("Cache-Control", `public, max-age=${seconds + STALE_MS / 1000}`);
  return new Response(body, { headers: packed });
}

function unpack(response: Response): Kept | undefined {
  const freshUntil = Number(response.headers.get(FRESH_UNTIL));
  if (!freshUntil) return undefined;
  const headers = new Headers(response.headers);
  headers.set("Cache-Control", headers.get(API_CONTROL) ?? "no-store");
  for (const name of [FRESH_UNTIL, API_CONTROL, "Age", "Expires", "CF-Cache-Status"])
    headers.delete(name);
  return { freshUntil, headers, body: response.body };
}

function cloudflareCache(): SharedCache | undefined {
  return (globalThis as { caches?: { default?: SharedCache } }).caches?.default;
}
