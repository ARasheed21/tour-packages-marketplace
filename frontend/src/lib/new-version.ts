/*
 * Each new version of the website has new file names. A tab that was open before asks for a page's
 * code under the old name, which is gone. Loading the page again gets the new version.
 */
const KEY = "tpm-reloaded-at";
/** A second try this soon would fail like the first, and could go on for ever. */
const ONCE_IN_MS = 60_000;

/** What Chrome, Firefox and Safari say, and Vite about a stylesheet. */
const MISSING_CODE =
  /dynamically imported module|importing a module script failed|not a valid javascript mime type|unable to preload css/i;

export function isMissingCode(error: unknown): boolean {
  return error instanceof Error && MISSING_CODE.test(error.message);
}

/** Whether loading the page again is likely to repair this error, and was not just tried. */
export function shouldReload(error: unknown, now = Date.now()): boolean {
  if (!isMissingCode(error)) return false;
  if (!navigator.onLine) return false;
  try {
    const last = sessionStorage.getItem(KEY) ?? "0";
    sessionStorage.setItem(KEY, last); // fails when the storage is full
    return Math.abs(now - Number(last)) > ONCE_IN_MS;
  } catch {
    return false; // Without a place to note it, it could go on for ever.
  }
}

/** Call before `reload`, so that it happens once. */
export function noteReload(): void {
  sessionStorage.setItem(KEY, String(Date.now()));
}

export function reload(): void {
  window.location.reload();
}
