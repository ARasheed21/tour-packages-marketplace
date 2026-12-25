/*
 * While the API's server wakes up, the edge gives visitors its last copy of public data, up to a
 * day old, and says so (worker/edge/cache.ts). Whoever shows such data can ask again for the new.
 */
const listeners = new Set<() => void>();
let seen = false;

export function onOldAnswer(listener: () => void): void {
  listeners.add(listener);
}

export function noticeOldAnswer(response: Response): void {
  if (response.headers.get("X-Edge-Cache") !== "STALE") return;
  seen = true;
  listeners.forEach((tell) => tell());
}

/** Whether there was an old answer since this was last asked. */
export function takeOldAnswers(): boolean {
  const had = seen;
  seen = false;
  return had;
}
