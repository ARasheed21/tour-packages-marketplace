/** What the steps share. Nothing here knows the marketplace; see config.ts for what does. */

/** Cloudflare's rate-limit binding: counts per location, approximately. */
export interface RateLimit {
  limit(options: { key: string }): Promise<{ success: boolean }>;
}

export interface Env {
  /** Where the API lives, such as https://….up.railway.app */
  API_ORIGIN: string;
  /** One of the API's EDGE_SECRETS. Set in Cloudflare, never in this repository. */
  EDGE_SECRET?: string;
  /** The older name of EDGE_SECRET. */
  PROXY_SECRET?: string;
  /** An API key that may run the scheduled jobs. A secret as well; see ../jobs.ts. */
  JOBS_API_KEY?: string;
  EDGE_GENERAL?: RateLimit;
  EDGE_AUTH?: RateLimit;
  /** "off" for tests in a browser, which all come from one address. */
  EDGE_LIMITS?: string;
}

/** The part of Cloudflare's ExecutionContext that is used: work that goes on after the answer. */
export interface Background {
  waitUntil(work: Promise<unknown>): void;
}

/** One request on its way through the steps. */
export interface Context {
  request: Request;
  url: URL;
  env: Env;
  background: Background;
  requestId: string;
  /** The visitor's address, as Cloudflare saw it. */
  address: string | null;
  /** For the log line. */
  notes: { cache?: "HIT" | "MISS" | "STALE"; refused?: string; retried?: boolean };
}
