/**
 * Sends what happens on a website to its analytics service, in small batches and without saying
 * who did it. Knows nothing about this website: another project can copy this folder as it is
 * (docs/analytics/README.md). It never throws and never shows an error.
 */

export interface AnalyticsEvent {
  name: string;
  /** What the event is about, such as a product. */
  subjectId?: string;
  props?: object;
}

export interface Analytics {
  track(event: AnalyticsEvent): void;
  /** Whether this person may be counted. `null`: not known yet, so events wait. */
  setAllowed(allowed: boolean | null): void;
  /** Sends what is waiting now instead of in a moment. */
  flush(): void;
  /** The person's own choice, kept in this browser. */
  optedOut(): boolean;
  setOptedOut(optedOut: boolean): void;
  /** The browser asks every site not to follow this person (Global Privacy Control). */
  refusedByBrowser(): boolean;
}

export interface Options {
  endpoint: string;
  fetch?: (url: string, init: RequestInit) => Promise<{ status: number }>;
  now?: () => number;
  storage?: Pick<Storage, "getItem" | "setItem" | "removeItem">;
}

export const SEND_AFTER_MS = 2_000;
export const RETRY_AFTER_MS = 3_000;
/** The same as in the API. */
export const MAX_BATCH = 20;
export const MAX_BYTES = 16_000;
export const MAX_WAITING = 100;
/** The only thing that is ever kept in the browser, and only once somebody opts out. */
export const OPT_OUT_KEY = "analytics-opt-out";

interface Waiting {
  id: string;
  at: number;
  event: AnalyticsEvent;
}

type Signals = Navigator & { globalPrivacyControl?: boolean };

export function createAnalytics({
  endpoint,
  fetch: send = (url, init) => globalThis.fetch(url, init),
  now = Date.now,
  storage = browserStorage(),
}: Options): Analytics {
  let allowed: boolean | null = null;
  let waiting: Waiting[] = [];
  let timer: ReturnType<typeof setTimeout> | undefined;
  /** For browsers that let nothing be kept. */
  let optedOutHere = false;

  const refusedByBrowser = () => (navigator as Signals).globalPrivacyControl === true;

  const optedOut = () => {
    try {
      // Read each time: another tab may have changed it.
      return optedOutHere || storage?.getItem(OPT_OUT_KEY) === "1";
    } catch {
      return optedOutHere;
    }
  };

  const off = () => allowed === false || navigator.webdriver || refusedByBrowser() || optedOut();

  const drop = () => {
    clearTimeout(timer);
    waiting = [];
  };

  const bodyOf = (batch: Waiting[]) =>
    JSON.stringify({
      events: batch.map(({ id, at, event }) => ({
        id,
        name: event.name,
        ...(event.subjectId ? { subject_id: event.subjectId } : {}),
        props: event.props ?? {},
        // Not the time itself: this device's clock may be wrong.
        age_ms: Math.max(0, Math.round(now() - at)),
      })),
      referrer: referrerHost(),
    });

  const post = async (batch: Waiting[], retry: boolean) => {
    try {
      const { status } = await send(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: bodyOf(batch),
        keepalive: true, // also when the page is being closed
        credentials: "omit",
      });
      // The server may have been waking up. The ids are the same, so nothing counts twice.
      if (retry && [502, 503, 504].includes(status))
        setTimeout(() => {
          if (allowed && !off()) void post(batch, false);
        }, RETRY_AFTER_MS);
    } catch {
      // Blocked or offline. These visits are not counted.
    }
  };

  /** The first events that fit into one call. One that is too large by itself is left out. */
  const nextBatch = () => {
    let count = Math.min(waiting.length, MAX_BATCH);
    while (count > 0 && byteLength(bodyOf(waiting.slice(0, count))) > MAX_BYTES)
      count = Math.floor(count / 2);
    const batch = waiting.slice(0, count);
    waiting = waiting.slice(Math.max(count, 1));
    return batch;
  };

  const flush = () => {
    if (!allowed) return;
    clearTimeout(timer);
    if (off()) return drop();
    while (waiting.length > 0) {
      const batch = nextBatch();
      if (batch.length > 0) void post(batch, true);
    }
  };

  const sendSoon = () => {
    if (!allowed || waiting.length === 0) return;
    if (waiting.length >= MAX_BATCH) return flush();
    clearTimeout(timer);
    timer = setTimeout(quietly(flush), SEND_AFTER_MS);
  };

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") quietly(flush)();
  });

  return {
    track: quietly((event) => {
      if (off() || waiting.length >= MAX_WAITING) return;
      waiting.push({ id: crypto.randomUUID(), at: now(), event });
      sendSoon();
    }),
    setAllowed: quietly((next) => {
      allowed = next;
      if (allowed === false) drop();
      else sendSoon();
    }),
    flush: quietly(flush),
    optedOut,
    setOptedOut: (next) => {
      optedOutHere = next;
      if (next) drop();
      try {
        if (next) storage?.setItem(OPT_OUT_KEY, "1");
        else storage?.removeItem(OPT_OUT_KEY);
      } catch {
        // It holds until the page is closed.
      }
    },
    refusedByBrowser,
  };
}

/** Counting may fail. The page it counts may not. */
function quietly<A extends unknown[]>(work: (...args: A) => void): (...args: A) => void {
  return (...args) => {
    try {
      work(...args);
    } catch {
      // Such as a browser without crypto.randomUUID.
    }
  };
}

function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

/** Only the site's name, never the page. The API keeps only what kind of site it is. */
function referrerHost(): string | null {
  try {
    return new URL(document.referrer).hostname || null;
  } catch {
    return null;
  }
}

/** Reading `localStorage` alone can already be refused. */
function browserStorage(): Storage | undefined {
  try {
    return localStorage;
  } catch {
    return undefined;
  }
}
