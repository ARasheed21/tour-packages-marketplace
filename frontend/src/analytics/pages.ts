import { matchPath } from "react-router";

import type { PageName } from "./events";

const PAGES: readonly [string, PageName][] = [
  ["/", "home"],
  ["/tours", "tours"],
  ["/tours/:tourId/:slug/book", "book"],
  ["/tours/:tourId/:slug?", "tour"],
  ["/login", "login"],
  ["/register", "register"],
  ["/forgot-password", "forgot_password"],
  ["/reset-password", "reset_password"],
  ["/account/bookings/*", "bookings"],
  ["/account/*", "account"],
  ["/notifications/*", "notifications"],
  ["/privacy", "privacy"],
];

/** The kind of page at an address. The address itself is never sent. */
export function pageAt(pathname: string): PageName {
  return PAGES.find(([pattern]) => matchPath(pattern, pathname))?.[1] ?? "other";
}
