/**
 * What differs between the live website and staging, decided when it is built. Cloudflare's build
 * settings of the staging Worker set both variables (docs/runbooks/staging.md); live sets none.
 */

/** Live's bucket, as public/_headers names it. */
const LIVE_BUCKET = "https://br-small-tooth-bhni2nrh.storage.c-10.eu-central-1.aws.neon.tech";

export interface HostedSettings {
  /** The address of this site's own bucket. */
  bucket?: string;
  /** Sample data only: say so on each page, and stay out of search engines. */
  testSite: boolean;
}

export function hostedSettings(env: Record<string, string | undefined>): HostedSettings {
  const bucket = env.MEDIA_ORIGIN || undefined;
  // It goes into the security headers as it is.
  if (bucket && !/^https:\/\/[a-z0-9.-]+$/.test(bucket))
    throw new Error("MEDIA_ORIGIN must look like https://bucket.example.com");
  const testSite = env.TEST_SITE === "on";
  // Otherwise staging would show live's photos, or none, and nobody would know why.
  if (testSite && !bucket) throw new Error("TEST_SITE=on also needs MEDIA_ORIGIN");
  return { bucket, testSite };
}

/** public/_headers for this site. */
export function headersFor(file: string, { bucket, testSite }: HostedSettings): string {
  if (!file.includes(LIVE_BUCKET)) throw new Error("public/_headers names another bucket");
  let result = bucket ? file.replaceAll(LIVE_BUCKET, bucket) : file;
  if (testSite) result = `${result.trimEnd()}\n  X-Robots-Tag: noindex, nofollow\n`;
  return result;
}

/** The bar on each page of a test site. In the page itself, so it is also there when a script fails. */
export const TEST_SITE_BAR = {
  tag: "div",
  attrs: {
    role: "note",
    style:
      "background:#7a2e00;color:#fff;font:14px/1.5 sans-serif;padding:6px 16px;text-align:center",
  },
  children: "Test site. The tours are samples, and nothing you book here is real.",
  injectTo: "body-prepend",
} as const;
