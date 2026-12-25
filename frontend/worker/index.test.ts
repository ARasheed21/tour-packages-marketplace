// @vitest-environment node
import { http, HttpResponse } from "msw";

import { server } from "@/test/server";

import { createEdge } from "./edge";
import { BLOCKS_TTL_MS, CALLBACK_PATH } from "./edge/config";
import type { Env, RateLimit } from "./edge/types";
import worker from "./index";

const ORIGIN = "https://api.example";
const SITE = "https://site.example";
const VISITOR = "203.0.113.7";
const env: Env = { API_ORIGIN: ORIGIN, EDGE_SECRET: "s".repeat(32) };
const JSON_TYPE = { "Content-Type": "application/json" };
const PUBLIC = "public, max-age=0, s-maxage=60";

/** What Cloudflare gives the Worker for work after the answer. `done` waits for that work. */
function background() {
  const work: Promise<unknown>[] = [];
  return {
    waitUntil: (promise: Promise<unknown>) => void work.push(promise),
    done: () => Promise.all(work),
  };
}

interface Options {
  env?: Partial<Env>;
  from?: string | null;
}

/** An edge of its own, so that no test sees what another one left in its memory. */
function makeEdge(shared?: Parameters<typeof createEdge>[0]) {
  const edge = createEdge(shared ?? (() => undefined));
  return async (path: string, init: RequestInit = {}, options: Options = {}) => {
    const request = new Request(SITE + path, init);
    if (options.from !== null) request.headers.set("CF-Connecting-IP", options.from ?? VISITOR);
    const after = background();
    const response = await edge(request, { ...env, ...options.env }, after);
    await after.done();
    return response;
  };
}

/** The API: remembers what reached it, and answers in turn (the last answer stays). */
function api(...answers: (() => Response)[]) {
  const seen: { request: Request; body: string }[] = [];
  server.use(
    http.get(`${ORIGIN}/internal/edge-config`, () =>
      HttpResponse.json({ version: "1", blocks: [] }),
    ),
    http.all(`${ORIGIN}/*`, async ({ request }) => {
      seen.push({ request, body: await request.clone().text() });
      const next = answers.length > 1 ? answers.shift() : answers[0];
      return (
        next?.() ?? HttpResponse.json({ ok: true }, { headers: { "X-Request-ID": "from-api" } })
      );
    }),
  );
  return seen;
}

async function code(response: Response): Promise<string> {
  const body = (await response.json()) as { error: { code: string; request_id: string } };
  expect(body.error.request_id).toBe(response.headers.get("X-Request-ID"));
  return body.error.code;
}

let lines: string[] = [];
beforeEach(() => {
  lines = [];
  vi.spyOn(console, "log").mockImplementation((line: string) => void lines.push(line));
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

describe("passing on", () => {
  it("leaves a request and its answer unchanged", async () => {
    const seen = api(() =>
      HttpResponse.json(
        { ok: true },
        { status: 201, headers: { "X-Request-ID": "req-1", "Set-Cookie": "a=1; HttpOnly" } },
      ),
    );
    const response = await makeEdge()("/api/v1/auth/login?x=1&y=%2F", {
      method: "POST",
      body: '{"email":"a@b.c"}',
      headers: { ...JSON_TYPE, Authorization: "Bearer t", Cookie: "r=1" },
    });
    const [{ request, body } = { request: new Request(SITE), body: "" }] = seen;
    expect(request.url).toBe(`${ORIGIN}/api/v1/auth/login?x=1&y=%2F`);
    expect(request.method).toBe("POST");
    expect(body).toBe('{"email":"a@b.c"}');
    expect(request.headers.get("Authorization")).toBe("Bearer t");
    expect(response.status).toBe(201);
    expect(response.headers.get("X-Request-ID")).toBe("req-1");
    expect(response.headers.get("Set-Cookie")).toBe("a=1; HttpOnly");
    expect(await response.json()).toEqual({ ok: true });
  });

  it("is what the Worker runs", async () => {
    api();
    const after = background();
    const response = await worker.fetch(new Request(`${SITE}/api/v1/me`), env, after);
    await after.done();
    expect(response.status).toBe(200);
  });

  it("only ever calls the API", async () => {
    const seen = api();
    await makeEdge()("/api//evil.example/x");
    expect(new URL(seen[0]?.request.url ?? "").origin).toBe(ORIGIN);
  });
});

describe("the allowlist", () => {
  it.each(["/docs", "/openapi.json"])("passes %s on", async (path) => {
    api();
    expect((await makeEdge()(path)).status).toBe(200);
  });

  it.each([
    "/internal/tick",
    "/metrics",
    "/docs/x",
    "/api/../internal/tick",
    "/api/%2e%2e/metrics",
  ])("answers 404 for %s itself", async (path) => {
    const seen = api();
    const response = await makeEdge()(path);
    expect(response.status).toBe(404);
    expect(await code(response)).toBe("NOT_FOUND");
    expect(seen).toHaveLength(0);
  });

  it("refuses methods the API doesn't know", async () => {
    const seen = api();
    const response = await makeEdge()("/api/v1/tours", { method: "PROPFIND" });
    expect(response.status).toBe(405);
    expect(seen).toHaveLength(0);
  });
});

describe("calls from other Workers", () => {
  const headers = { "CF-Worker": "elsewhere.example" };

  it("are refused before they reach the API or count as a visitor", async () => {
    const seen = api();
    const limit = vi.fn(() => Promise.resolve({ success: true }));
    const response = await makeEdge()(
      "/api/v1/me",
      { headers },
      { env: { EDGE_GENERAL: { limit } } },
    );
    expect(response.status).toBe(403);
    expect(await code(response)).toBe("FORBIDDEN");
    expect(seen).toHaveLength(0);
    expect(limit).not.toHaveBeenCalled();
  });

  it("may still report a payment, but their address is not believed", async () => {
    const seen = api();
    const response = await makeEdge()(CALLBACK_PATH, { method: "POST", body: "{}", headers });
    expect(response.status).toBe(200);
    expect(seen[0]?.request.headers.get("X-Visitor-IP")).toBeNull();
  });
});

describe("headers", () => {
  const made = {
    "X-Visitor-IP": "6.6.6.6",
    "X-Proxy-Secret": "guess",
    "X-Edge-Colo": "XXX",
    "X-Edge-Country": "FR",
    "X-Real-IP": "6.6.6.6",
    "X-Forwarded-For": "6.6.6.6",
    "X-Forwarded-Host": "evil.example",
    Forwarded: "for=6.6.6.6",
  };

  it("tells the API the visitor's address, and drops what the visitor made up", async () => {
    const seen = api();
    await makeEdge()("/api/v1/me", { headers: made });
    const headers = seen[0]?.request.headers;
    expect(headers?.get("X-Visitor-IP")).toBe(VISITOR);
    expect(headers?.get("X-Proxy-Secret")).toBe(env.EDGE_SECRET);
    for (const name of [
      "X-Edge-Colo",
      "X-Edge-Country",
      "X-Real-IP",
      "X-Forwarded-For",
      "X-Forwarded-Host",
      "Forwarded",
    ])
      expect(headers?.has(name), name).toBe(false);
  });

  it("drops them without a secret of its own too", async () => {
    const seen = api();
    await makeEdge()("/api/v1/me", { headers: made }, { env: { EDGE_SECRET: undefined } });
    expect(seen[0]?.request.headers.has("X-Visitor-IP")).toBe(false);
    expect(seen[0]?.request.headers.has("X-Proxy-Secret")).toBe(false);
  });

  it("still takes the secret by its older name", async () => {
    const seen = api();
    await makeEdge()("/api/v1/me", {}, { env: { EDGE_SECRET: undefined, PROXY_SECRET: "old" } });
    expect(seen[0]?.request.headers.get("X-Proxy-Secret")).toBe("old");
  });

  it.each([
    ["EG", "EG"],
    ["XX", null], // Cloudflare doesn't know
    ["T1", null], // Tor
    [undefined, null],
  ])("tells the API the country %s as %s, whatever the visitor says", async (country, told) => {
    const seen = api();
    const request = new Request(`${SITE}/api/v1/me`, { headers: { "X-Edge-Country": "FR" } });
    Object.assign(request, { cf: { country, colo: "FRA" } });
    const after = background();
    await createEdge(() => undefined)(request, env, after);
    await after.done();
    expect(seen[0]?.request.headers.get("X-Edge-Country")).toBe(told);
    expect(seen[0]?.request.headers.get("X-Edge-Colo")).toBe("FRA");
  });

  it("gives every request an id, and keeps a proper one", async () => {
    const seen = api();
    const edge = makeEdge();
    await edge("/api/v1/me");
    await edge("/api/v1/me", { headers: { "X-Request-ID": "mine-1" } });
    await edge("/api/v1/me", { headers: { "X-Request-ID": "not proper!" } });
    const ids = seen.map(({ request }) => request.headers.get("X-Request-ID"));
    expect(ids[0]).toMatch(/^req_[0-9a-f]{32}$/);
    expect(ids[1]).toBe("mine-1");
    expect(ids[2]).toMatch(/^req_[0-9a-f]{32}$/);
  });
});

describe("the block list", () => {
  function blocked(...blocks: string[]) {
    let asked = 0;
    const answer = { fails: false, secret: "" as string | null };
    server.use(
      http.get(`${ORIGIN}/internal/edge-config`, ({ request }) => {
        asked += 1;
        answer.secret = request.headers.get("X-Proxy-Secret");
        return answer.fails
          ? new HttpResponse(null, { status: 503 })
          : HttpResponse.json({ version: "1", blocks }, { headers: { ETag: '"1"' } });
      }),
    );
    return { answer, asked: () => asked };
  }

  it("turns blocked networks away once it has the list, without holding anyone up", async () => {
    const seen = api();
    const list = blocked("203.0.113.0/24", "2001:db8::/48");
    const edge = makeEdge();
    expect((await edge("/api/v1/me")).status).toBe(200); // the API itself decides on this one
    expect(list.answer.secret).toBe(env.EDGE_SECRET);
    const refused = await edge("/api/v1/me");
    expect(refused.status).toBe(403);
    expect(await code(refused)).toBe("BLOCKED");
    expect((await edge("/api/v1/me", {}, { from: "2001:db8:0:1::9" })).status).toBe(403);
    expect((await edge("/api/v1/me", {}, { from: "::ffff:203.0.113.9" })).status).toBe(403);
    expect((await edge("/api/v1/me", {}, { from: "198.51.100.1" })).status).toBe(200);
    expect(seen).toHaveLength(2);
    expect(list.asked()).toBe(1);
  });

  it("asks again after a minute, and keeps the last list when that fails", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      api();
      const list = blocked("203.0.113.0/24");
      const edge = makeEdge();
      await edge("/api/v1/me", {}, { from: "198.51.100.1" });
      list.answer.fails = true;
      vi.advanceTimersByTime(BLOCKS_TTL_MS + 1);
      await edge("/api/v1/me", {}, { from: "198.51.100.1" });
      expect(list.asked()).toBe(2);
      expect((await edge("/api/v1/me")).status).toBe(403);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("size and rate limits", () => {
  it("refuses a body that says it is too large, except for photos", async () => {
    const seen = api();
    const edge = makeEdge();
    const send = (path: string, length: number) =>
      edge(path, { method: "PUT", body: "x", headers: { "Content-Length": String(length) } });
    const refused = await send("/api/v1/me", 1_048_577);
    expect(refused.status).toBe(413);
    expect(await code(refused)).toBe("PAYLOAD_TOO_LARGE");
    expect((await send("/api/v1/media/m1/content", 10_485_760)).status).toBe(200);
    expect((await send("/api/v1/media/m1/content", 11_000_000)).status).toBe(413);
    expect(seen).toHaveLength(1);
  });

  it("never holds up the payment company's messages, up to their own size", async () => {
    const seen = api();
    server.use(
      http.get(`${ORIGIN}/internal/edge-config`, () =>
        HttpResponse.json({ version: "1", blocks: ["203.0.113.0/24"] }),
      ),
    );
    const edge = makeEdge();
    const settings = { EDGE_GENERAL: limiter(1) };
    const send = (length = 1) =>
      edge(
        `${CALLBACK_PATH}?hmac=1`,
        { method: "POST", body: "x", headers: { "Content-Length": String(length) } },
        { env: settings },
      );
    await edge("/api/v1/me", {}, { env: settings });
    expect((await edge("/api/v1/me", {}, { env: settings })).status).toBe(403);
    expect((await send()).status).toBe(200);
    expect((await send()).status).toBe(200);
    expect((await send(65_537)).status).toBe(413);
    expect(new URL(seen.at(-1)?.request.url ?? "").search).toBe("?hmac=1");
  });

  function limiter(allowed: number) {
    const keys: string[] = [];
    const limit: RateLimit["limit"] = ({ key }) => {
      keys.push(key);
      return Promise.resolve({ success: keys.length <= allowed });
    };
    return { keys, limit };
  }

  it("stops a flood from one address, sooner on sign-in", async () => {
    const seen = api();
    const settings = { EDGE_GENERAL: limiter(3), EDGE_AUTH: limiter(1) };
    const edge = makeEdge();
    const login = () => edge("/api/v1/auth/login", { method: "POST" }, { env: settings });
    expect((await login()).status).toBe(200);
    const refused = await login();
    expect(refused.status).toBe(429);
    expect(refused.headers.get("Retry-After")).toBe("60");
    expect(await code(refused)).toBe("RATE_LIMITED");
    expect((await edge("/api/v1/me", {}, { env: settings })).status).toBe(200);
    expect((await edge("/api/v1/me", {}, { env: settings })).status).toBe(429);
    expect(seen).toHaveLength(2);
  });

  it("counts a whole IPv6 home as one, and can be turned off", async () => {
    api();
    const general = limiter(100);
    const edge = makeEdge();
    for (const from of ["2001:db8:0:1::9", "2001:db8:0:1:ffff::1"])
      await edge("/api/v1/me", {}, { from, env: { EDGE_GENERAL: general } });
    expect(new Set(general.keys).size).toBe(1);
    await edge("/api/v1/me", {}, { env: { EDGE_GENERAL: general, EDGE_LIMITS: "off" } });
    expect(general.keys).toHaveLength(2);
  });

  it("lets requests through when the limiter fails", async () => {
    api();
    const broken = { limit: () => Promise.reject(new Error("down")) };
    expect((await makeEdge()("/api/v1/me", {}, { env: { EDGE_GENERAL: broken } })).status).toBe(
      200,
    );
  });
});

describe("a server that does not answer", () => {
  const asleep = () => new HttpResponse("Application failed to respond", { status: 502 });

  it("is asked once more for a read", async () => {
    const seen = api(asleep, () => HttpResponse.json({ ok: true }));
    expect((await makeEdge()("/api/v1/me")).status).toBe(200);
    expect(seen).toHaveLength(2);
  });

  it("is never asked again for a change", async () => {
    const seen = api(asleep);
    const response = await makeEdge()("/api/v1/bookings", { method: "POST", body: "{}" });
    expect(response.status).toBe(502);
    expect(await code(response)).toBe("UPSTREAM_UNAVAILABLE");
    expect(seen).toHaveLength(1);
  });

  it("is not asked again when the API itself says it is busy", async () => {
    const seen = api(() =>
      HttpResponse.json(
        { error: { code: "SERVER_BUSY" } },
        { status: 503, headers: { "X-Request-ID": "r", "Retry-After": "2" } },
      ),
    );
    const response = await makeEdge()("/api/v1/me");
    expect(response.headers.get("Retry-After")).toBe("2");
    expect(seen).toHaveLength(1);
  });

  it("gives the website an answer it understands when the network fails", async () => {
    api(() => HttpResponse.error());
    const response = await makeEdge()("/api/v1/me");
    expect(response.status).toBe(502);
    expect(await code(response)).toBe("UPSTREAM_UNAVAILABLE");
  });

  it("gets a limited time", async () => {
    api(() => HttpResponse.error());
    const expired = AbortSignal.abort(new DOMException("late", "TimeoutError"));
    vi.spyOn(AbortSignal, "timeout").mockReturnValue(expired);
    const response = await makeEdge()("/api/v1/me");
    expect(response.status).toBe(504);
    expect(await code(response)).toBe("UPSTREAM_TIMEOUT");
  });
});

describe("the cache", () => {
  let count = 0;
  const tours =
    (headers: Record<string, string> = {}) =>
    () =>
      HttpResponse.json(
        { n: ++count },
        { headers: { "Cache-Control": PUBLIC, "X-Request-ID": `from-api-${count}`, ...headers } },
      );
  beforeEach(() => {
    count = 0;
  });

  it("answers the second visitor itself, with an id of their own", async () => {
    const seen = api(tours({ RateLimit: '"x";r=1' }));
    const edge = makeEdge();
    const first = await edge("/api/v1/tours?sort=newest");
    expect(first.headers.get("X-Edge-Cache")).toBe("MISS");
    const second = await edge("/api/v1/tours?sort=newest");
    expect(second.headers.get("X-Edge-Cache")).toBe("HIT");
    expect(await second.json()).toEqual(await first.json());
    expect(second.headers.get("X-Request-ID")).toMatch(/^req_/);
    expect(second.headers.has("RateLimit")).toBe(false);
    expect((await edge("/api/v1/tours?sort=rating")).headers.get("X-Edge-Cache")).toBe("MISS");
    expect(seen).toHaveLength(2);
  });

  describe("after the time the API gave", () => {
    const HOUR = 3_600_000;
    const later = (ms: number) => void vi.advanceTimersByTime(ms);
    const label = (response: Response) => response.headers.get("X-Edge-Cache");
    /** Cloudflare's cache of one location, for several isolates. */
    function location() {
      const kept = new Map<string, { response: Response; until: number }>();
      return () => ({
        match: (key: string) => {
          const found = kept.get(key);
          return Promise.resolve(
            found && found.until > Date.now() ? found.response.clone() : undefined,
          );
        },
        put: (key: string, response: Response) => {
          // Like Cloudflare: s-maxage before max-age.
          const control = response.headers.get("Cache-Control") ?? "";
          const age = /s-maxage=(\d+)/.exec(control) ?? /max-age=(\d+)/.exec(control);
          kept.set(key, { response, until: Date.now() + Number(age?.[1] ?? 0) * 1000 });
          return Promise.resolve();
        },
        delete: (key: string) => Promise.resolve(kept.delete(key)),
      });
    }
    beforeEach(() => void vi.useFakeTimers({ toFake: ["Date"] }));
    afterEach(() => void vi.useRealTimers());

    it("still answers at once, and gets a new answer for the next visitor", async () => {
      const seen = api(tours());
      const edge = makeEdge();
      await edge("/api/v1/tours");
      later(60_001);
      const old = await edge("/api/v1/tours", { headers: { "If-None-Match": '"x"' } });
      expect(label(old)).toBe("STALE");
      expect(old.headers.get("Cache-Control")).toBe(PUBLIC);
      expect(await old.json()).toEqual({ n: 1 });
      expect(seen[1]?.request.headers.has("If-None-Match")).toBe(false);
      expect(seen[1]?.request.headers.get("X-Visitor-IP")).toBe(VISITOR);
      const next = await edge("/api/v1/tours");
      expect(label(next)).toBe("HIT");
      expect(await next.json()).toEqual({ n: 2 });
      expect(seen).toHaveLength(2);
    });

    it("does not make the visitor wait for the API", async () => {
      api(tours());
      const edge = createEdge(() => undefined);
      const ask = async () => {
        const after = background();
        return { after, response: await edge(new Request(`${SITE}/api/v1/tours`), env, after) };
      };
      await (await ask()).after.done();
      later(60_001);
      let wake = () => {};
      const asleep = new Promise<void>((resolve) => (wake = resolve));
      let asked = 0;
      server.use(
        http.get(`${ORIGIN}/api/v1/tours`, async () => {
          asked++;
          await asleep;
          return HttpResponse.json({ n: "new" }, { headers: { "Cache-Control": PUBLIC } });
        }),
      );
      const [one, two] = [await ask(), await ask()];
      expect([label(one.response), label(two.response)]).toEqual(["STALE", "STALE"]);
      wake();
      await Promise.all([one.after.done(), two.after.done()]);
      expect(asked).toBe(1);
      expect(await (await ask()).response.json()).toEqual({ n: "new" });
    });

    it("tries again later when a refresh was cut off", async () => {
      const seen = api(tours());
      const edge = createEdge(() => undefined);
      const ask = async (after: { waitUntil(work: Promise<unknown>): void }) =>
        edge(new Request(`${SITE}/api/v1/tours`), env, after);
      const first = background();
      await ask(first);
      await first.done();
      later(60_001);
      // Cloudflare stopped the Worker: the work neither ends nor fails.
      const never = vi.spyOn(globalThis, "fetch").mockReturnValue(new Promise(() => undefined));
      await ask({ waitUntil: () => undefined });
      never.mockRestore();
      later(60_001);
      const after = background();
      await ask(after);
      await after.done();
      expect(seen).toHaveLength(2);
    });

    it.each([
      ["is down", () => HttpResponse.json({}, { status: 503, headers: { "X-Request-ID": "a" } })],
      ["is busy", () => HttpResponse.json({}, { status: 429 })],
      [
        "blocks the visitor who asks",
        () => HttpResponse.json({}, { status: 403, headers: { "X-Request-ID": "a" } }),
      ],
      ["is not there, says its host", () => HttpResponse.json({}, { status: 404 })],
    ])("keeps the answer while the API %s", async (_, trouble) => {
      const seen = api(tours(), trouble, trouble, tours());
      const edge = makeEdge(location());
      await edge("/api/v1/tours");
      for (let hour = 0; hour < 3; hour++) {
        later(HOUR);
        const response = await edge("/api/v1/tours");
        expect(label(response)).toBe("STALE");
        expect(await response.json()).toEqual({ n: 1 });
      }
      expect(await (await edge("/api/v1/tours")).json()).toEqual({ n: 2 });
      expect(seen).toHaveLength(4);
    });

    it.each([
      ["is gone", () => HttpResponse.json({}, { status: 404, headers: { "X-Request-ID": "a" } })],
      ["is no longer public", tours({ "Cache-Control": "no-store" })],
    ])("drops an answer that %s, in every isolate", async (_, gone) => {
      const seen = api(tours(), gone);
      const shared = location();
      const edge = makeEdge(shared);
      await edge("/api/v1/tours/1");
      later(60_001);
      await edge("/api/v1/tours/1");
      expect((await edge("/api/v1/tours/1")).headers.has("X-Edge-Cache")).toBe(false);
      expect((await makeEdge(shared)("/api/v1/tours/1")).headers.has("X-Edge-Cache")).toBe(false);
      expect(seen).toHaveLength(4);
    });

    it("has an old answer for an isolate that just started", async () => {
      api(tours());
      const shared = location();
      await makeEdge(shared)("/api/v1/tours");
      later(HOUR);
      const response = await makeEdge(shared)("/api/v1/tours");
      expect(label(response)).toBe("STALE");
      expect(await response.json()).toEqual({ n: 1 });
    });

    it("forgets after a day", async () => {
      api(tours());
      const edge = makeEdge(location());
      await edge("/api/v1/tours");
      later(60_000 + 24 * HOUR + 1);
      const response = await edge("/api/v1/tours");
      expect(label(response)).toBe("MISS");
      expect(await response.json()).toEqual({ n: 2 });
    });

    it("prefers the newer answer of another isolate to its own old one", async () => {
      const seen = api(tours());
      const shared = location();
      const one = makeEdge(shared);
      await one("/api/v1/tours");
      later(60_001);
      await makeEdge(shared)("/api/v1/tours"); // old, and refreshed for all
      const response = await one("/api/v1/tours");
      expect(label(response)).toBe("HIT");
      expect(response.headers.get("Cache-Control")).toBe(PUBLIC);
      expect([...response.headers.keys()].filter((name) => name.startsWith("x-kept"))).toEqual([]);
      expect(await response.json()).toEqual({ n: 2 });
      expect(seen).toHaveLength(2);
    });
  });

  it.each<[string, string, RequestInit]>([
    ["a signed-in person", "/api/v1/tours", { headers: { Authorization: "Bearer t" } }],
    ["a machine with a key", "/api/v1/tours", { headers: { "X-API-Key": "k" } }],
    ["a change", "/api/v1/tours", { method: "POST" }],
    ["signing in", "/api/v1/auth/google/nonce", {}],
  ])("is not used for %s", async (_, path, init) => {
    const seen = api(tours());
    const edge = makeEdge();
    await edge(path, init);
    const again = await edge(path, init);
    expect(again.headers.has("X-Edge-Cache")).toBe(false);
    // Nor does what they saw reach anybody else.
    await edge(path);
    expect(seen).toHaveLength(3);
  });

  it.each([
    ["the API doesn't allow", tours({ "Cache-Control": "no-store" })],
    ["sets a cookie", tours({ "Set-Cookie": "a=1" })],
    [
      "is an error",
      () => HttpResponse.json({}, { status: 404, headers: { "Cache-Control": PUBLIC } }),
    ],
  ])("never keeps an answer that %s", async (_, answer) => {
    const seen = api(answer);
    const edge = makeEdge();
    await edge("/api/v1/tours");
    await edge("/api/v1/tours");
    expect(seen).toHaveLength(2);
  });

  it("shares with other isolates through Cloudflare's cache", async () => {
    const seen = api(tours());
    const kept = new Map<string, Response>();
    const shared = () => ({
      match: (key: string) => Promise.resolve(kept.get(key)?.clone()),
      put: (key: string, response: Response) => Promise.resolve(void kept.set(key, response)),
      delete: (key: string) => Promise.resolve(kept.delete(key)),
    });
    await makeEdge(shared)("/api/v1/tours");
    const other = await makeEdge(shared)("/api/v1/tours");
    expect(other.headers.get("X-Edge-Cache")).toBe("HIT");
    expect(await other.json()).toEqual({ n: 1 });
    expect(seen).toHaveLength(1);
  });
});

it("logs one line per request, without anything personal", async () => {
  api();
  await makeEdge()("/api/v1/tours/01a26763?q=secret", { headers: { Authorization: "Bearer t" } });
  expect(lines).toHaveLength(1);
  expect(JSON.parse(lines[0] ?? "")).toMatchObject({
    event: "edge_request",
    method: "GET",
    route: "tours",
    status: 200,
  });
  for (const secret of [VISITOR, "secret", "Bearer", "01a26763"])
    expect(lines[0]).not.toContain(secret);
});
