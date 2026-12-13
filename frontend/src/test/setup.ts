import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";

import { setAccessToken } from "@/auth/token";

import { server } from "./server";

beforeAll(() => server.listen({ onUnhandledFrame: "error" }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  setAccessToken(null);
});
afterAll(() => server.close());
