export type AdminListName =
  | "providers"
  | "tours"
  | "bookings"
  | "payments"
  | "reviews"
  | "users"
  | "categories"
  | "destinations"
  | "cancellation-policies"
  | "notifications"
  | "media"
  | "analytics"
  | "settings"
  | "blocks"
  | "api-keys"
  | "audit-log";

export const ADMIN = "/admin";

/** A list, narrowed down by what is given. */
export function listPath(list: AdminListName, filter: Record<string, string> = {}): string {
  const query = new URLSearchParams(filter).toString();
  return `${ADMIN}/${list}${query ? `?${query}` : ""}`;
}

export function onePath(list: "providers" | "tours" | "bookings" | "users", id: string): string {
  return `${ADMIN}/${list}/${id}`;
}
