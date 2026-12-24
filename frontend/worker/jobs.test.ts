// @vitest-environment node
import { http, HttpResponse } from "msw";

import { server } from "@/test/server";

import type { Env } from "./edge/types";
import worker from "./index";
import { runJobs, TICK_PATH } from "./jobs";

const env: Env = { API_ORIGIN: "https://api.example", JOBS_API_KEY: "key-for-jobs" };
const done = () => HttpResponse.json({ jobs: { expire_bookings: 2, reminders: 0 } });
const status = (code: number) => () => new HttpResponse(null, { status: code });

/** The API: remembers what reached it, and answers in turn (the last answer stays). */
function api(...answers: (() => Response)[]) {
  const seen: Request[] = [];
  server.use(
    http.post(env.API_ORIGIN + TICK_PATH, ({ request }) => {
      seen.push(request);
      return (answers.length > 1 ? answers.shift() : answers[0])?.() ?? done();
    }),
  );
  return seen;
}

const wait = vi.fn(() => Promise.resolve());
let lines: string[] = [];
beforeEach(() => {
  wait.mockClear();
  lines = [];
  vi.spyOn(console, "log").mockImplementation((line: string) => void lines.push(line));
  vi.spyOn(console, "warn").mockImplementation(() => undefined);
});

it("runs the jobs with the key when Cloudflare says it is time", async () => {
  const seen = api(done);
  await worker.scheduled(undefined, env);
  expect(seen).toHaveLength(1);
  expect(seen[0]?.headers.get("X-API-Key")).toBe("key-for-jobs");
  expect(JSON.parse(lines[0] ?? "")).toMatchObject({
    event: "jobs_run",
    request_id: seen[0]?.headers.get("X-Request-ID"),
    jobs: { expire_bookings: 2 },
  });
  expect(lines.join()).not.toContain("key-for-jobs");
});

it("waits for a sleeping server", async () => {
  const seen = api(status(502), () => HttpResponse.error(), done);
  await runJobs(env, wait);
  expect(seen).toHaveLength(3);
  expect(wait).toHaveBeenCalledTimes(2);
});

it("fails when the server never wakes up", async () => {
  const seen = api(status(502));
  await expect(runJobs(env, wait)).rejects.toThrow("status 502");
  expect(seen).toHaveLength(4);
});

it("fails at once when the key is refused", async () => {
  const seen = api(status(404));
  await expect(runJobs(env, wait)).rejects.toThrow("status 404");
  expect(seen).toHaveLength(1);
});

it("fails when one of the jobs did", async () => {
  api(() => HttpResponse.json({ jobs: { reminders: -1, retention: 0 } }));
  await expect(runJobs(env, wait)).rejects.toThrow("Jobs failed: reminders, request");
});

it("fails when a job could not handle everything", async () => {
  api(() =>
    HttpResponse.json({ jobs: { reminders: 0 }, failed_items: { reminders: 2 }, skipped: [] }),
  );
  await expect(runJobs(env, wait)).rejects.toThrow("Jobs failed: reminders (2 items), request");
});

it("says so when it has no key", async () => {
  const seen = api(done);
  await expect(runJobs({ ...env, JOBS_API_KEY: undefined }, wait)).rejects.toThrow("not set");
  expect(seen).toHaveLength(0);
});
