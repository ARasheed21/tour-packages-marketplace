/// <reference types="vitest/config" />
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath, URL } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

import { headersFor, hostedSettings, TEST_SITE_BAR } from "./build/hosted.ts";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  // The browser only talks to this dev server. It passes /api and /media on to the API on this
  // PC, so the sign-in cookie stays first-party, exactly as it will be behind Cloudflare.
  const apiTarget = env.API_PROXY_TARGET || "http://localhost:8000";

  // Which version a browser runs, for crash reports. In the page and not in the code: there it would
  // give every file a new name with every commit.
  const version = /^[0-9a-f]{12}/.exec(env.WORKERS_CI_COMMIT_SHA)?.[0] ?? "dev";
  const appVersion: Plugin = {
    name: "app-version",
    transformIndexHtml: () => [
      { tag: "meta", attrs: { name: "app-version", content: version }, injectTo: "head" },
    ],
  };

  const hosted = hostedSettings(env);
  const staging: Plugin = {
    name: "staging",
    transformIndexHtml: () => (hosted.testSite ? [TEST_SITE_BAR] : []),
    // Vite has copied public/ by then.
    writeBundle: ({ dir = "dist" }) => {
      const file = `${dir}/_headers`;
      writeFileSync(file, headersFor(readFileSync(file, "utf8"), hosted));
    },
  };

  return {
    plugins: [react(), tailwindcss(), appVersion, staging],
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        "/api": { target: apiTarget, changeOrigin: true },
        "/media": { target: apiTarget, changeOrigin: true },
      },
    },
    build: {
      // React, the router and the dialog primitives make up most of the first download (~160 kB
      // gzipped). Pages are split off already; see src/app/router.tsx.
      chunkSizeWarningLimit: 600,
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      css: false,
      restoreMocks: true,
      testTimeout: 20_000,
      coverage: {
        // Only with `npm test -- --coverage`. Raised by hand: docs/runbooks/release.md.
        include: ["src/**/*.{ts,tsx}", "worker/**/*.ts", "build/**/*.ts"],
        exclude: ["src/api/schema.d.ts", "src/test/**", "**/*.test.{ts,tsx}"],
        reporter: ["text-summary"],
        thresholds: { statements: 94, branches: 86.5, functions: 94, lines: 95 },
      },
    },
  };
});
