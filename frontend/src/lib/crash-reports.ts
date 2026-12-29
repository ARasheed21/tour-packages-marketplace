import { ApiError } from "@/api/errors";
import type { components } from "@/api/schema";

import { isMissingCode } from "./new-version";

type Report = components["schemas"]["WebsiteErrorIn"];

/*
 * Tells our API that the website broke in this browser: the kind of error and where in our code.
 * Never the message or the address, which can hold what somebody typed. The API only takes the
 * formats below (backend/app/modules/website_errors).
 */
const NAME = /^[A-Z][A-Za-z]{0,39}$/;
const PAGE = /^(\/|(\/([a-z][a-z-]*|:[A-Za-z]+\??|\*))+)$/;
const VERSION = /^[0-9a-f]{12}$/;
const REQUEST_ID = /^[A-Za-z0-9._-]{1,64}$/;
const PLACE = /^\/assets\/[A-Za-z0-9_.-]{1,80}\.js$/;
/** The first address with a line and a column in it, whichever browser wrote the stack. */
const FIRST_PLACE = /([a-z-]+:\/\/[^\s()@]+?):(\d{1,7}):(\d{1,7})/i;

/** A page that breaks over and over must not fill the log. */
const MOST = 5;
/** An answer older than this has nothing to do with an error now. */
const RECENT_MS = 60_000;

const reported = new Set<string>();
let lastAnswer: { id: string; at: number } | null = null;
let findPage: () => string = () => "/*";

/** Called with every answer of the API, so that an error can name the last one before it. */
export function rememberAnswer(response: Response): void {
  const id = response.headers.get("X-Request-ID");
  if (id && REQUEST_ID.test(id)) lastAnswer = { id, at: Date.now() };
}

/** How to find the page's pattern, such as /tours/:tourId. The router knows. */
export function nameThePage(find: () => string): void {
  findPage = find;
}

/** For tests. */
export function forgetReports(): void {
  reported.clear();
  lastAnswer = null;
}

function placeOf(error: Error): string | null {
  // The stack starts with the message in Chrome, and that could have an address in it.
  const stack = (error.stack ?? "").replace(error.message, "");
  const [, address, line, column] = FIRST_PLACE.exec(stack) ?? [];
  if (!address?.startsWith(`${window.location.origin}/`)) return null;
  const file = address.slice(window.location.origin.length);
  return PLACE.test(file) ? `${file}:${line}:${column}` : null;
}

function describe(kind: Report["kind"], error: unknown): Report | null {
  // The API has its own log, and somebody who left is not a problem.
  if (error instanceof ApiError) return null;
  const name = (error as { name?: unknown } | null)?.name;
  if (name === "AbortError") return null;
  const place = error instanceof Error ? placeOf(error) : null;
  // Extensions and other companies' scripts run in the page too. A broken page is ours anyhow.
  if (kind !== "page" && place === null) return null;
  const page = findPage();
  const version = document.querySelector<HTMLMetaElement>('meta[name="app-version"]')?.content;
  const recent = lastAnswer !== null && Date.now() - lastAnswer.at < RECENT_MS;
  return {
    kind,
    name: isMissingCode(error)
      ? "MissingCode"
      : typeof name === "string" && NAME.test(name)
        ? name
        : "Error",
    page: page.length <= 120 && PAGE.test(page) ? page : "/*",
    version: version && VERSION.test(version) ? version : "dev",
    place,
    request_id: recent && lastAnswer ? lastAnswer.id : null,
  };
}

export function reportCrash(kind: Report["kind"], error: unknown): void {
  try {
    const report = describe(kind, error);
    if (!report) return;
    const same = [report.kind, report.name, report.page, report.place].join(" ");
    if (reported.has(same) || reported.size >= MOST) return;
    reported.add(same);
    // Not the API client: it adds the access token, and signs people out when that fails.
    void fetch("/api/v1/website-errors", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(report),
      credentials: "omit",
      keepalive: true, // also when the person closes the broken page at once
    }).catch(() => undefined);
  } catch {
    // An error here must not become the next one to report.
  }
}

/** Errors outside the pages: in a click, a timer or a promise nobody waited for. */
export function watchForCrashes(): () => void {
  const onError = (event: ErrorEvent) => reportCrash("script", event.error);
  const onRejection = (event: PromiseRejectionEvent) => reportCrash("promise", event.reason);
  window.addEventListener("error", onError);
  window.addEventListener("unhandledrejection", onRejection);
  return () => {
    window.removeEventListener("error", onError);
    window.removeEventListener("unhandledrejection", onRejection);
  };
}
