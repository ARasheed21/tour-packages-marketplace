/**
 * The API's scheduled jobs, started on time by Cloudflare (`triggers` in wrangler.jsonc). The API
 * sleeps when nobody uses it, so it can't start them itself, and GitHub's schedule runs hours late.
 * A run that fails is red in Cloudflare; the next one does what it left.
 */
import { requestId } from "./edge/headers";
import type { Env } from "./edge/types";

export const TICK_PATH = "/internal/tick";
/** The API stops a run after 55 seconds. */
const TIMEOUT_MS = 60_000;
/** Together over a minute: a sleeping server answers 502 at first, and may take that long. */
const WAITS_MS: readonly number[] = [10_000, 20_000, 40_000];
/** What the API answers for a job that failed. The others did run. */
const FAILED = -1;

interface Result {
  jobs: Record<string, number>;
  /** By job, how many things it could not handle. */
  failed_items?: Record<string, number>;
  /** Jobs that no time was left for. The next run does them. */
  skipped?: string[];
}

export async function runJobs(
  env: Env,
  wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
): Promise<void> {
  if (!env.JOBS_API_KEY) throw new Error("JOBS_API_KEY is not set, so the jobs did not run.");
  const id = requestId(new Request(env.API_ORIGIN));
  const response = await ask(env.API_ORIGIN + TICK_PATH, env.JOBS_API_KEY, id, wait);
  if (!response.ok) {
    await response.body?.cancel();
    // 404 is how the API refuses a key that is wrong, expired or may not run jobs.
    throw new Error(`The jobs did not run: status ${response.status}, request ${id}.`);
  }
  const { jobs, failed_items = {}, skipped = [] } = (await response.json()) as Result;
  console.log(JSON.stringify({ event: "jobs_run", request_id: id, jobs, failed_items, skipped }));
  const failed = [
    ...Object.keys(jobs).filter((name) => jobs[name] === FAILED),
    ...Object.entries(failed_items).map(([name, count]) => `${name} (${count} items)`),
  ];
  if (failed.length > 0) throw new Error(`Jobs failed: ${failed.join(", ")}, request ${id}.`);
}

/** Tries again while the server wakes up. Two runs at once are safe: each skips the other's rows. */
async function ask(
  url: string,
  key: string,
  id: string,
  wait: (ms: number) => Promise<void>,
): Promise<Response> {
  for (const ms of WAITS_MS) {
    try {
      const response = await post(url, key, id);
      if (response.status < 500) return response;
      await response.body?.cancel();
      console.warn(`The API answered ${response.status}. Trying again.`);
    } catch (error) {
      console.warn("The API could not be reached. Trying again.", String(error));
    }
    await wait(ms);
  }
  return post(url, key, id);
}

function post(url: string, key: string, id: string): Promise<Response> {
  return fetch(url, {
    method: "POST",
    headers: { "X-API-Key": key, "X-Request-ID": id },
    redirect: "manual",
    signal: AbortSignal.timeout(TIMEOUT_MS),
  });
}
