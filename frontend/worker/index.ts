/**
 * The website's server on Cloudflare. Pages and scripts are plain files that Cloudflare serves
 * itself; only the addresses in `run_worker_first` (wrangler.jsonc) run this code. It passes them on
 * to the API, so the browser sees one address and the sign-in cookie is never a third-party one,
 * and turns away what the API need not see (worker/edge, docs/runbooks/website.md).
 */
import { createEdge } from "./edge";

export type { Env } from "./edge/types";

export default { fetch: createEdge() };
