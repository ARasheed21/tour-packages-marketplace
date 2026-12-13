/**
 * The website's server on Cloudflare. Pages and scripts are plain files that Cloudflare serves
 * itself; only `/api/*` runs this code (see wrangler.jsonc). It passes the call on to the API, so
 * the browser sees one address and the sign-in cookie is never a third-party one.
 */
export interface Env {
  /** Where the API lives, such as https://….up.railway.app */
  API_ORIGIN: string;
  /** The same value as PROXY_SECRET of the API. Set in Cloudflare, never in this repository. */
  PROXY_SECRET?: string;
}

async function passOn(request: Request, env: Env): Promise<Response> {
  const { pathname, search } = new URL(request.url);
  const target = new Request(env.API_ORIGIN + pathname + search, request);

  // A visitor could send these too. Only what is set here may reach the API.
  target.headers.delete("X-Visitor-IP");
  target.headers.delete("X-Proxy-Secret");
  const visitor = request.headers.get("CF-Connecting-IP");
  if (env.PROXY_SECRET && visitor) {
    target.headers.set("X-Visitor-IP", visitor);
    target.headers.set("X-Proxy-Secret", env.PROXY_SECRET);
  } else if (!env.PROXY_SECRET) {
    console.warn("PROXY_SECRET is not set: all visitors share one rate limit.");
  }

  try {
    return await fetch(target, { redirect: "manual" });
  } catch (error) {
    console.error("The API could not be reached.", error);
    return new Response("The API could not be reached.", { status: 502 });
  }
}

export default { fetch: passOn };
