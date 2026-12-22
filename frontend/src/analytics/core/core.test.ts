import {
  type Analytics,
  type AnalyticsEvent,
  createAnalytics,
  MAX_WAITING,
  OPT_OUT_KEY,
  type Options,
  RETRY_AFTER_MS,
  SEND_AFTER_MS,
} from "./index";

interface Body {
  events: { id: string; name: string; subject_id?: string; props: object; age_ms: number }[];
  referrer: string | null;
}

/** Remembers the calls, and answers them in turn (the last answer stays). */
function makeServer(...answers: (number | Error)[]) {
  const calls: { url: string; init: RequestInit; body: Body }[] = [];
  const fetch: Options["fetch"] = (url, init) => {
    const answer = answers[Math.min(calls.length, answers.length - 1)] ?? 204;
    calls.push({ url, init, body: JSON.parse(init.body as string) as Body });
    return answer instanceof Error ? Promise.reject(answer) : Promise.resolve({ status: answer });
  };
  return { calls, fetch, names: () => calls.map(({ body }) => body.events.map((e) => e.name)) };
}

function start(answers: (number | Error)[] = [], options: Partial<Options> = {}) {
  const server = makeServer(...answers);
  const analytics = createAnalytics({ endpoint: "/collect", fetch: server.fetch, ...options });
  return { ...server, analytics };
}

const seen = (name = "seen"): AnalyticsEvent => ({ name });
const many = (analytics: Analytics, count: number) => {
  for (let i = 0; i < count; i += 1) analytics.track(seen(`n${i}`));
};

function browserSays(signal: "globalPrivacyControl" | "webdriver", value: boolean): void {
  Object.defineProperty(navigator, signal, { value, configurable: true });
}

function setVisibility(state: DocumentVisibilityState): void {
  Object.defineProperty(document, "visibilityState", { value: state, configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
});
afterEach(() => {
  vi.useRealTimers();
  for (const signal of ["globalPrivacyControl", "webdriver"])
    Reflect.deleteProperty(navigator, signal);
  Reflect.deleteProperty(document, "visibilityState");
  localStorage.clear();
});

describe("sending", () => {
  it("sends together what happens within a moment, without saying who it is", async () => {
    const { analytics, calls } = start();
    analytics.setAllowed(true);
    analytics.track({ name: "opened", subjectId: "s1", props: { price: "5.00" } });
    await vi.advanceTimersByTimeAsync(1_500);
    analytics.track(seen());
    await vi.advanceTimersByTimeAsync(SEND_AFTER_MS - 1);
    expect(calls).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1);

    expect(calls).toHaveLength(1);
    const [{ url, init, body } = { url: "", init: {}, body: { events: [], referrer: "" } }] = calls;
    expect(url).toBe("/collect");
    expect(init).toMatchObject({ method: "POST", keepalive: true, credentials: "omit" });
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
    expect(body.referrer).toBeNull();
    expect(body.events).toMatchObject([
      { name: "opened", subject_id: "s1", props: { price: "5.00" }, age_ms: 3_500 },
      { name: "seen", props: {}, age_ms: 2_000 },
    ]);
    expect(body.events[1]).not.toHaveProperty("subject_id");
    expect(body.events[0]?.id).toMatch(/^[0-9a-f-]{36}$/);
    expect(body.events[0]?.id).not.toBe(body.events[1]?.id);
  });

  it("names the site the person came from, never its page", async () => {
    vi.spyOn(document, "referrer", "get").mockReturnValue("https://www.google.com/search?q=mona");
    const { analytics, calls } = start();
    analytics.setAllowed(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls[0]?.body.referrer).toBe("www.google.com");
    expect(calls[0]?.init.body).not.toContain("mona");
  });

  it("doesn't wait once there are twenty", () => {
    const { analytics, calls } = start();
    analytics.setAllowed(true);
    many(analytics, 19);
    expect(calls).toHaveLength(0);
    analytics.track(seen());
    expect(calls[0]?.body.events).toHaveLength(20);
  });

  it("sends at once when the page is hidden", () => {
    const { analytics, calls } = start();
    analytics.setAllowed(true);
    analytics.track(seen());
    setVisibility("visible");
    expect(calls).toHaveLength(0);
    setVisibility("hidden");
    expect(calls).toHaveLength(1);
  });

  it("keeps each call small, and leaves out what never fits", () => {
    const { analytics, calls, names } = start();
    const props = { text: "é".repeat(2_500) }; // 5 kB
    for (const name of ["a", "b", "c", "d"]) analytics.track({ name, props });
    analytics.track({ name: "huge", props: { text: "x".repeat(20_000) } });
    analytics.track(seen("last"));
    analytics.setAllowed(true);
    analytics.flush();
    expect(names().flat()).toEqual(["a", "b", "c", "d", "last"]);
    for (const { init } of calls)
      expect(new TextEncoder().encode(init.body as string).length).toBeLessThan(16_384);
  });

  it("never dates an event in the future when the clock is set back", async () => {
    let clock = 10_000;
    const { analytics, calls } = start([], { now: () => clock });
    analytics.setAllowed(true);
    analytics.track(seen());
    clock = 0;
    await vi.runAllTimersAsync();
    expect(calls[0]?.body.events[0]?.age_ms).toBe(0);
  });
});

describe("when it goes wrong", () => {
  it.each([502, 503, 504])("tries once more after a %s, with the same ids", async (status) => {
    const { analytics, calls } = start([status]);
    analytics.setAllowed(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(2);
    const [first, second] = calls.map(({ body }) => body.events[0]);
    expect(second?.id).toBe(first?.id);
    expect(second?.age_ms).toBe((first?.age_ms ?? 0) + RETRY_AFTER_MS);
  });

  it.each([204, 429, 500, new TypeError("blocked")])("doesn't after %s", async (answer) => {
    const { analytics, calls } = start([answer]);
    analytics.setAllowed(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
  });

  it("doesn't try again for somebody who has opted out meanwhile", async () => {
    const { analytics, calls } = start([503]);
    analytics.setAllowed(true);
    analytics.track(seen());
    await vi.advanceTimersByTimeAsync(SEND_AFTER_MS);
    analytics.setOptedOut(true);
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
  });

  it("never throws", () => {
    const { analytics } = start([], {
      fetch: () => {
        throw new Error("no fetch");
      },
    });
    analytics.setAllowed(true);
    vi.spyOn(crypto, "randomUUID").mockImplementationOnce(() => {
      throw new Error("not a secure page");
    });
    const loop: Record<string, unknown> = {};
    loop.itself = loop;
    expect(() => {
      analytics.track(seen());
      analytics.track({ name: "loop", props: loop });
      analytics.flush();
    }).not.toThrow();
  });
});

describe("permission", () => {
  it("waits until it is known whether this person may be counted", async () => {
    const { analytics, names } = start();
    analytics.track(seen("early"));
    setVisibility("hidden");
    await vi.runAllTimersAsync();
    expect(names()).toEqual([]);
    analytics.setAllowed(true);
    await vi.runAllTimersAsync();
    expect(names()).toEqual([["early"]]);
  });

  it("forgets what is waiting when the answer is no", async () => {
    const { analytics, names } = start();
    analytics.track(seen("early"));
    analytics.setAllowed(false);
    analytics.track(seen("meanwhile"));
    analytics.setAllowed(true);
    analytics.track(seen("later"));
    await vi.runAllTimersAsync();
    expect(names()).toEqual([["later"]]);
  });

  it("keeps at most a hundred", () => {
    const { analytics, names } = start();
    many(analytics, MAX_WAITING + 5);
    analytics.setAllowed(true);
    expect(names().map((batch) => batch.length)).toEqual([20, 20, 20, 20, 20]);
    expect(names().flat().at(-1)).toBe("n99");
  });

  it.each(["globalPrivacyControl", "webdriver"] as const)("respects %s", async (signal) => {
    browserSays(signal, true);
    const { analytics, calls } = start();
    analytics.setAllowed(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(0);
    expect(analytics.refusedByBrowser()).toBe(signal === "globalPrivacyControl");
  });
});

describe("opting out", () => {
  it("stops at once and stays after a reload, until the person changes their mind", async () => {
    const { analytics, calls, fetch } = start();
    analytics.setAllowed(true);
    analytics.track(seen());
    expect(localStorage).toHaveLength(0); // nothing is kept unless somebody opts out
    analytics.setOptedOut(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(0);
    expect(localStorage.getItem(OPT_OUT_KEY)).toBe("1");

    const reloaded = createAnalytics({ endpoint: "/collect", fetch });
    reloaded.setAllowed(true);
    expect(reloaded.optedOut()).toBe(true);
    reloaded.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(0);

    reloaded.setOptedOut(false);
    expect(localStorage).toHaveLength(0);
    reloaded.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
  });

  it("works for this page where nothing may be kept", async () => {
    const refuse = () => {
      throw new Error("denied");
    };
    const storage = { getItem: refuse, setItem: refuse, removeItem: refuse };
    const { analytics, calls } = start([], { storage });
    analytics.setAllowed(true);
    expect(analytics.optedOut()).toBe(false);
    analytics.setOptedOut(true);
    expect(analytics.optedOut()).toBe(true);
    analytics.track(seen());
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(0);
  });
});
