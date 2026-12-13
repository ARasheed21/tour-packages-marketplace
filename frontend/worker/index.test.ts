// @vitest-environment node
import { http, HttpResponse } from "msw";

import { server } from "@/test/server";

import worker, { type Env } from "./index";

const ORIGIN = "https://api.example";
const SITE = "https://site.example";
const env: Env = { API_ORIGIN: ORIGIN, PROXY_SECRET: "s".repeat(32) };

/** Passes one request through the Worker and returns what reached the API. */
async function passOn(path: string, init: RequestInit = {}, settings: Env = env) {
  let seen: { request: Request; body: string } | undefined;
  server.use(
    http.all(`${ORIGIN}/*`, async ({ request }) => {
      seen = { request, body: await request.clone().text() };
      return HttpResponse.json(
        { ok: true },
        { status: 201, headers: { "X-Request-ID": "req-1", "Set-Cookie": "a=1; HttpOnly" } },
      );
    }),
  );
  const response = await worker.fetch(new Request(SITE + path, init), settings);
  if (!seen) throw new Error("Nothing reached the API.");
  return { response, ...seen };
}

describe("the website's server", () => {
  it("passes a request and its answer on unchanged", async () => {
    const { request, body, response } = await passOn("/api/v1/auth/login?x=1&y=%2F", {
      method: "POST",
      body: '{"email":"a@b.c"}',
      headers: { "Content-Type": "application/json", Authorization: "Bearer t", Cookie: "r=1" },
    });
    expect(request.url).toBe(`${ORIGIN}/api/v1/auth/login?x=1&y=%2F`);
    expect(request.method).toBe("POST");
    expect(body).toBe('{"email":"a@b.c"}');
    expect(request.headers.get("Authorization")).toBe("Bearer t");
    expect(response.status).toBe(201);
    expect(response.headers.get("X-Request-ID")).toBe("req-1");
    expect(response.headers.get("Set-Cookie")).toBe("a=1; HttpOnly");
    expect(await response.json()).toEqual({ ok: true });
  });

  it("tells the API the visitor's address, with the secret", async () => {
    const { request } = await passOn("/api/v1/tours", {
      headers: { "CF-Connecting-IP": "203.0.113.7" },
    });
    expect(request.headers.get("X-Visitor-IP")).toBe("203.0.113.7");
    expect(request.headers.get("X-Proxy-Secret")).toBe(env.PROXY_SECRET);
  });

  it("drops an address or a secret the visitor made up", async () => {
    const made = { "X-Visitor-IP": "6.6.6.6", "X-Proxy-Secret": "guess" };
    const known = await passOn("/api/v1/tours", {
      headers: { ...made, "CF-Connecting-IP": "203.0.113.7" },
    });
    expect(known.request.headers.get("X-Visitor-IP")).toBe("203.0.113.7");
    const unknown = await passOn("/api/v1/tours", { headers: made }, { API_ORIGIN: ORIGIN });
    expect(unknown.request.headers.has("X-Visitor-IP")).toBe(false);
    expect(unknown.request.headers.has("X-Proxy-Secret")).toBe(false);
  });

  it("only ever calls the API", async () => {
    const { request } = await passOn("/api//evil.example/x");
    expect(new URL(request.url).origin).toBe(ORIGIN);
  });

  it("answers 502 when the API can't be reached, which the website retries", async () => {
    server.use(http.all(`${ORIGIN}/*`, () => HttpResponse.error()));
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const response = await worker.fetch(new Request(`${SITE}/api/v1/tours`), env);
    expect(response.status).toBe(502);
  });
});
