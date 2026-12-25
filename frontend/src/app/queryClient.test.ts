import { QueryObserver } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";

import { categoriesQuery } from "@/features/tours/api";
import { API } from "@/test/handlers";
import { server } from "@/test/server";
import { CITY_TOURS } from "@/test/tours";

import { createQueryClient } from "./queryClient";

/** The edge gives its last copy so many times, and then the API's new answer. */
function serve(old: number) {
  let asked = 0;
  server.use(
    http.get(`${API}/categories`, () => {
      const stale = ++asked <= old;
      return HttpResponse.json([{ ...CITY_TOURS, name: stale ? "Old" : "New" }], {
        headers: { "X-Edge-Cache": stale ? "STALE" : "HIT" },
      });
    }),
  );
  return () => asked;
}

describe("An old answer from the edge", () => {
  beforeEach(() => void vi.useFakeTimers({ shouldAdvanceTime: true }));
  afterEach(() => void vi.useRealTimers());

  it("is replaced on screen as soon as there is a new one", async () => {
    const asked = serve(2);
    const observer = new QueryObserver(createQueryClient(), categoriesQuery);
    const stop = observer.subscribe(() => undefined);
    const name = () => observer.getCurrentResult().data?.[0]?.name;
    await vi.waitFor(() => expect(name()).toBe("Old"));
    await vi.advanceTimersByTimeAsync(2_000);
    await vi.waitFor(() => expect(asked()).toBe(2));
    expect(name()).toBe("Old");
    await vi.advanceTimersByTimeAsync(5_000);
    await vi.waitFor(() => expect(name()).toBe("New"));
    await vi.advanceTimersByTimeAsync(120_000);
    expect(asked()).toBe(3);
    stop();
  });

  it("is not asked about for ever while the API is down", async () => {
    const asked = serve(Infinity);
    const observer = new QueryObserver(createQueryClient(), categoriesQuery);
    const stop = observer.subscribe(() => undefined);
    await vi.waitFor(() => expect(observer.getCurrentResult().data).toBeDefined());
    await vi.advanceTimersByTimeAsync(300_000);
    expect(asked()).toBe(5);
    stop();
  });
});
