/**
 * Cloudflare Turnstile: shows the API that a person sends a form. Its script loads only on pages
 * that need it. Nearly everybody sees nothing; somebody it is unsure about gets a box to tick.
 */
import { ApiError } from "@/api/errors";

// The site key of the Turnstile widget (public). Empty: the check is off.
const FROM_BUILD: unknown = import.meta.env.VITE_TURNSTILE_SITE_KEY;
const SITE_KEY: string = typeof FROM_BUILD === "string" ? FROM_BUILD : "";

const SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
const LOAD_MS = 10_000;
/** With nothing to do for the person. When they get a box to tick, they have as long as it lasts. */
const QUIET_MS = 20_000;

interface Turnstile {
  render(
    parent: HTMLElement,
    options: {
      sitekey: string;
      action: string;
      appearance: "interaction-only";
      callback: (token: string) => void;
      "error-callback": () => void;
      "timeout-callback": () => void;
      "before-interactive-callback": () => void;
    },
  ): string | undefined;
  remove(widget: string): void;
}

declare global {
  interface Window {
    turnstile?: Turnstile;
  }
}

/** The same code as when the API refuses a token, so pages show one message. */
function failed(): ApiError {
  return new ApiError({
    code: "HUMAN_CHECK_FAILED",
    message: "The bot check did not finish.",
    status: 403,
  });
}

let loading: Promise<Turnstile> | null = null;

function load(): Promise<Turnstile> {
  if (window.turnstile) return Promise.resolve(window.turnstile);
  loading ??= new Promise<Turnstile>((resolve, reject) => {
    const script = document.createElement("script");
    const fail = () => {
      loading = null; // the next try may work
      script.remove();
      reject(failed());
    };
    const timer = setTimeout(fail, LOAD_MS);
    script.src = SCRIPT;
    script.async = true;
    script.onload = () => {
      clearTimeout(timer);
      if (window.turnstile) resolve(window.turnstile);
      else fail();
    };
    script.onerror = () => {
      clearTimeout(timer);
      fail();
    };
    document.head.appendChild(script);
  });
  return loading;
}

/** Loads the script while the person fills in the form, so sending it does not wait. */
export function prepareHumanCheck(): void {
  if (SITE_KEY) load().catch(() => undefined);
}

/** A token for one form, or null while the check is off. */
export async function humanToken(action: string): Promise<string | null> {
  if (!SITE_KEY) return null;
  const turnstile = await load();
  const place = document.createElement("div");
  place.className = "fixed inset-x-0 bottom-4 z-50 flex justify-center";
  document.body.appendChild(place);
  let widget: string | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await new Promise<string>((resolve, reject) => {
      const fail = () => reject(failed());
      timer = setTimeout(fail, QUIET_MS);
      widget = turnstile.render(place, {
        sitekey: SITE_KEY,
        action,
        appearance: "interaction-only",
        callback: resolve,
        "error-callback": fail,
        "timeout-callback": fail,
        "before-interactive-callback": () => clearTimeout(timer),
      });
    });
  } finally {
    clearTimeout(timer);
    if (widget) turnstile.remove(widget);
    place.remove();
  }
}
