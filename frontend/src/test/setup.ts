import "@testing-library/jest-dom/vitest";

import { cleanup, configure } from "@testing-library/react";

import { setAccessToken } from "@/auth/token";

import { server } from "./server";

// The first visit to a page also loads its code, which can take over a second on a busy PC.
configure({ asyncUtilTimeout: 5000 });

// jsdom has no scrolling. The router scrolls to the top of each new page. The tests of the
// Cloudflare Worker run without a window.
if (typeof window !== "undefined") window.scrollTo = () => undefined;

beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  setAccessToken(null);
});
afterAll(() => server.close());
