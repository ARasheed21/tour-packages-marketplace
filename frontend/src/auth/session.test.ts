import { http, HttpResponse } from "msw";

import { api, unwrap } from "@/api/client";
import { API, apiError, makeUser, tokenFor } from "@/test/handlers";
import { server } from "@/test/server";

import { askAgainLater, onSessionChange, refreshSession, restoreSession } from "./session";
import { getAccessToken, setAccessToken } from "./token";

describe("refreshSession", () => {
  it("sends one refresh request for many callers, because the API rotates the cookie", async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/auth/refresh`, () => {
        calls += 1;
        return HttpResponse.json(tokenFor(makeUser(), "fresh"));
      }),
    );

    const results = await Promise.all([refreshSession(), refreshSession(), refreshSession()]);

    expect(calls).toBe(1);
    expect(results.every((r) => r?.access_token === "fresh")).toBe(true);
    expect(getAccessToken()).toBe("fresh");
  });

  it("signs out when the cookie is missing or reused", async () => {
    setAccessToken("old");
    server.use(http.post(`${API}/auth/refresh`, () => apiError(401, "REFRESH_TOKEN_REUSED")));
    const seen: unknown[] = [];
    const stop = onSessionChange((user) => seen.push(user));

    await expect(refreshSession()).resolves.toBeNull();

    stop();
    expect(getAccessToken()).toBeNull();
    expect(seen).toEqual([null]);
  });
});

describe("restoreSession", () => {
  it("waits for an API that is still waking up, so nobody looks signed out", async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/auth/refresh`, () => {
        calls += 1;
        return calls < 3
          ? new HttpResponse("Bad gateway", { status: 502 })
          : HttpResponse.json(tokenFor(makeUser(), "fresh"));
      }),
    );
    await expect(restoreSession([1, 1, 1])).resolves.toMatchObject({ access_token: "fresh" });
    expect(calls).toBe(3);
  });

  it("gives up in the end, and at once when trying again can't help", async () => {
    let calls = 0;
    const answer = (status: number) =>
      http.post(`${API}/auth/refresh`, () => {
        calls += 1;
        return new HttpResponse("", { status });
      });
    server.use(answer(503));
    await expect(restoreSession([1, 1])).rejects.toMatchObject({ status: 503 });
    expect(calls).toBe(3);

    calls = 0;
    server.use(answer(500));
    await expect(restoreSession([1, 1])).rejects.toMatchObject({ status: 500 });
    expect(calls).toBe(1);
  });
});

describe("askAgainLater", () => {
  it("signs the person in when the API comes back after all", async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/auth/refresh`, () => {
        calls += 1;
        return calls < 3
          ? new HttpResponse("Bad gateway", { status: 502 })
          : HttpResponse.json(tokenFor(makeUser(), "late"));
      }),
    );
    await askAgainLater(() => false, [1, 1, 1, 1]);
    expect(calls).toBe(3);
    expect(getAccessToken()).toBe("late");
  });

  it("stops once it is known who is signed in", async () => {
    let calls = 0;
    server.use(
      http.post(`${API}/auth/refresh`, () => {
        calls += 1;
        return new HttpResponse("Bad gateway", { status: 502 });
      }),
    );
    await askAgainLater(() => calls === 1, [1, 1, 1]);
    expect(calls).toBe(1);
  });
});

describe("api client", () => {
  it("sends the access token", async () => {
    setAccessToken("abc");
    let auth: string | null = null;
    server.use(
      http.get(`${API}/me`, ({ request }) => {
        auth = request.headers.get("Authorization");
        return HttpResponse.json(makeUser());
      }),
    );

    await unwrap(api.GET("/api/v1/me"));

    expect(auth).toBe("Bearer abc");
  });

  it("refreshes an expired token once and repeats the request", async () => {
    setAccessToken("expired");
    const seen: (string | null)[] = [];
    server.use(
      http.get(`${API}/me`, ({ request }) => {
        const auth = request.headers.get("Authorization");
        seen.push(auth);
        return auth === "Bearer fresh"
          ? HttpResponse.json(makeUser({ name: "After refresh" }))
          : apiError(401, "TOKEN_EXPIRED");
      }),
      http.post(`${API}/auth/refresh`, () => HttpResponse.json(tokenFor(makeUser(), "fresh"))),
    );

    const me = await unwrap(api.GET("/api/v1/me"));

    expect(me.name).toBe("After refresh");
    expect(seen).toEqual(["Bearer expired", "Bearer fresh"]);
  });

  it("gives up with the original error when the refresh fails", async () => {
    setAccessToken("expired");
    server.use(
      http.get(`${API}/me`, () => apiError(401, "TOKEN_EXPIRED")),
      http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED")),
    );

    await expect(unwrap(api.GET("/api/v1/me"))).rejects.toMatchObject({ code: "TOKEN_EXPIRED" });
  });

  it("turns a network failure into NETWORK_ERROR", async () => {
    server.use(http.get(`${API}/me`, () => HttpResponse.error()));

    await expect(unwrap(api.GET("/api/v1/me"))).rejects.toMatchObject({ code: "NETWORK_ERROR" });
  });
});
