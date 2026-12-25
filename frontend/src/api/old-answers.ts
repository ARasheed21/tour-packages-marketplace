/*
 * While the API's server wakes up, the edge gives visitors its last copy of public data, up to a
 * day old, and says so (worker/edge/cache.ts). Whoever shows such data can ask again for the new.
 */
const listeners = new Set<() => void>();

export function onOldAnswer(listener: () => void): void {
  listeners.add(listener);
}

export function noticeOldAnswer(response: Response): void {
  if (response.headers.get("X-Edge-Cache") === "STALE") listeners.forEach((tell) => tell());
}
