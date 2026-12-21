import { http, HttpResponse } from "msw";

import { ApiError } from "@/api/errors";
import { API, apiError, makeUser, tokenFor } from "@/test/handlers";
import { server } from "@/test/server";

type Options = Record<string, unknown> & { callback: (token: string) => void };

/** The website built with a site key, and a pretend Turnstile that does what a test says. */
async function withTurnstile(act: (options: Options) => void) {
  vi.resetModules();
  vi.stubEnv("VITE_TURNSTILE_SITE_KEY", "site-key");
  const remove = vi.fn();
  const render = vi.fn((_: HTMLElement, options: Options) => {
    queueMicrotask(() => act(options));
    return "widget-1";
  });
  window.turnstile = { render, remove };
  return { render, remove, auth: await import("./api"), check: await import("./humanCheck") };
}

afterEach(() => {
  delete window.turnstile;
  vi.unstubAllEnvs();
});

const REGISTRATION = {
  account_type: "traveler" as const,
  name: "Mona Hassan",
  email: "mona@example.com",
  phone: null,
  password: "Passw0rd!",
};
const LOGIN = { email: "mona@example.com", password: "Passw0rd!" };

it("is off without a site key", async () => {
  const { humanToken } = await import("./humanCheck");
  expect(await humanToken("register")).toBeNull();
  expect(document.querySelector("script[src*=challenges]")).toBeNull();
});

it("sends a token with a registration, and tidies up", async () => {
  const seen: (string | null)[] = [];
  server.use(
    http.post(`${API}/auth/register`, ({ request }) => {
      seen.push(request.headers.get("X-Human-Check"));
      return HttpResponse.json(makeUser(), { status: 201 });
    }),
    http.post(`${API}/auth/login`, ({ request }) => {
      seen.push(request.headers.get("X-Human-Check"));
      return HttpResponse.json(tokenFor(makeUser()));
    }),
  );
  const { auth, render, remove } = await withTurnstile(({ callback }) => callback("person"));
  await auth.register(REGISTRATION);
  expect(seen).toEqual(["person", null]); // signing in needs none until passwords were wrong
  expect(render.mock.calls[0]?.[1]).toMatchObject({ sitekey: "site-key", action: "register" });
  expect(remove).toHaveBeenCalledWith("widget-1");
  expect(document.querySelector(".fixed")).toBeNull();
});

it("shows the check at login only when the API asks for it", async () => {
  const seen: (string | null)[] = [];
  server.use(
    http.post(`${API}/auth/login`, ({ request }) => {
      const token = request.headers.get("X-Human-Check");
      seen.push(token);
      return token ? HttpResponse.json(tokenFor(makeUser())) : apiError(403, "HUMAN_CHECK_FAILED");
    }),
  );
  const { auth } = await withTurnstile(({ callback }) => callback("person"));
  expect((await auth.login(LOGIN)).email).toBe(LOGIN.email);
  expect(seen).toEqual([null, "person"]);
});

it("says so when the check fails", async () => {
  const { check } = await withTurnstile((options) => (options["error-callback"] as () => void)());
  const error: unknown = await check.humanToken("register").catch((problem: unknown) => problem);
  // Another copy of the module made it, so compare what matters.
  expect(error).toMatchObject({ name: ApiError.name, code: "HUMAN_CHECK_FAILED" });
});
