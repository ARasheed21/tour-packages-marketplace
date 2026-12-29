import { http, HttpResponse } from "msw";

import { ApiError, networkError } from "@/api/errors";
import { server } from "@/test/server";

import {
  forgetReports,
  nameThePage,
  reportCrash,
  rememberAnswer,
  watchForCrashes,
} from "./crash-reports";

const HERE = window.location.origin;
let sent: unknown[] = [];

function broken(options: { at?: string; name?: string; message?: string } = {}): Error {
  const error = new TypeError(options.message ?? "mona@example.com is not a function");
  if (options.name) error.name = options.name;
  error.stack = `TypeError: ${error.message}\n    at Yt (${options.at ?? `${HERE}/assets/TourPage-B1x_9.js:10:2417`})\n    at ${HERE}/assets/index-a.js:1:2`;
  return error;
}

const settled = () => new Promise((resolve) => setTimeout(resolve, 50));

beforeEach(() => {
  sent = [];
  forgetReports();
  nameThePage(() => "/tours/:tourId/:slug?");
  document.head.innerHTML = '<meta name="app-version" content="abc123456789">';
  server.use(
    http.post("/api/v1/website-errors", async ({ request }) => {
      expect(request.headers.get("Authorization")).toBeNull();
      sent.push(await request.json());
      return new HttpResponse(null, { status: 204 });
    }),
  );
});

it("names the error, the page, the version and the place, and nothing else", async () => {
  rememberAnswer(new Response(null, { headers: { "X-Request-ID": "req_1" } }));
  reportCrash("page", broken());
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({
    kind: "page",
    name: "TypeError",
    page: "/tours/:tourId/:slug?",
    version: "abc123456789",
    place: "/assets/TourPage-B1x_9.js:10:2417",
    request_id: "req_1",
  });
});

it("reads the place in Firefox and Safari too", async () => {
  const error = broken();
  error.stack = `Yt@${HERE}/assets/TourPage-B1x_9.js:10:2417\n@${HERE}/assets/index-a.js:1:2`;
  reportCrash("script", error);
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ place: "/assets/TourPage-B1x_9.js:10:2417" });
});

it("reports a page that broke in a way it can't describe", async () => {
  rememberAnswer(new Response(null, { headers: { "X-Request-ID": "not valid!" } }));
  document.head.innerHTML = "";
  nameThePage(() => "/Not A Pattern");
  reportCrash("page", "just a text");
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toEqual({
    kind: "page",
    name: "Error",
    page: "/*",
    version: "dev",
    place: null,
    request_id: null,
  });
});

it("doesn't blame an old answer", async () => {
  vi.spyOn(Date, "now").mockReturnValueOnce(Date.now() - 120_000);
  rememberAnswer(new Response(null, { headers: { "X-Request-ID": "req_old" } }));
  reportCrash("page", broken());
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ request_id: null });
});

it("says when the code of a page could not be downloaded", async () => {
  reportCrash("page", new TypeError("Failed to fetch dynamically imported module: https://x/a.js"));
  await vi.waitFor(() => expect(sent).toHaveLength(1));
  expect(sent[0]).toMatchObject({ name: "MissingCode", place: null });
});

it("reports the same error once, and at most five", async () => {
  reportCrash("script", broken());
  reportCrash("script", broken());
  for (let line = 1; line < 10; line++) {
    reportCrash("script", broken({ at: `${HERE}/assets/index-a.js:${line}:1` }));
  }
  await settled();
  expect(sent).toHaveLength(5);
});

it.each([
  ["an answer of the API, which knows about it", networkError()],
  [
    "a refused request",
    new ApiError({ code: "NOT_FOUND", message: "We couldn't find that.", status: 404 }),
  ],
  ["something that was cancelled", new DOMException("stopped", "AbortError")],
])("ignores %s", async (_, error) => {
  reportCrash("page", error);
  await settled();
  expect(sent).toHaveLength(0);
});

it.each([
  ["a browser extension", "chrome-extension://abcdef/content.js:1:1"],
  ["another website's script", "https://accounts.google.com/gsi/client:1:1"],
])("ignores errors of %s", async (_, at) => {
  reportCrash("script", broken({ at }));
  reportCrash("promise", broken({ at }));
  await settled();
  expect(sent).toHaveLength(0);
});

it("hears errors outside the pages, and never fails itself", async () => {
  server.use(http.post("/api/v1/website-errors", () => HttpResponse.error()));
  const failed = vi.fn();
  window.addEventListener("unhandledrejection", failed);
  const stop = watchForCrashes();
  const spy = vi.spyOn(window, "fetch");
  window.dispatchEvent(new ErrorEvent("error", { error: broken() }));
  window.dispatchEvent(new ErrorEvent("error", { message: "Script error." }));
  const rejection = Object.assign(new Event("unhandledrejection"), {
    reason: broken({ at: `${HERE}/assets/index-a.js:3:1` }),
  });
  window.dispatchEvent(rejection);
  await settled();
  expect(spy).toHaveBeenCalledTimes(2);
  expect(failed).toHaveBeenCalledTimes(1); // only the one above
  stop();
  window.removeEventListener("unhandledrejection", failed);
});
