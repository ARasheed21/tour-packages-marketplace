import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { headersFor, hostedSettings } from "./hosted";

const file = readFileSync("public/_headers", "utf8");
const bucket = "https://staging-bucket.example.com";

describe("the live website", () => {
  it("is built as before, without any setting", () => {
    expect(headersFor(file, hostedSettings({}))).toBe(file);
    expect(file).not.toContain("noindex");
  });
});

describe("staging", () => {
  const headers = headersFor(file, hostedSettings({ TEST_SITE: "on", MEDIA_ORIGIN: bucket }));

  it("only allows its own bucket", () => {
    expect(headers.split(bucket)).toHaveLength(3); // photos, and uploads
    expect(headers).not.toContain("neon.tech");
  });

  it("stays out of search engines, with a header that belongs to every page", () => {
    expect(headers).toMatch(/^\/\*\n( {2}.+\n)* {2}X-Robots-Tag: noindex, nofollow\n$/m);
  });

  it("isn't built without its bucket", () => {
    expect(() => hostedSettings({ TEST_SITE: "on" })).toThrow("MEDIA_ORIGIN");
  });

  it.each(["http://x.example.com", "https://x.example.com; script-src *", "x", "https://x/y"])(
    "refuses %s in the security headers",
    (address) => {
      expect(() => hostedSettings({ MEDIA_ORIGIN: address })).toThrow("MEDIA_ORIGIN");
    },
  );
});
