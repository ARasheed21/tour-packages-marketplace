export type AdminListName =
  | "providers"
  | "tours"
  | "bookings"
  | "payments"
  | "payouts"
  | "reviews"
  | "users"
  | "categories"
  | "destinations"
  | "cancellation-policies"
  | "notifications"
  | "media"
  | "analytics"
  | "pricing"
  | "search"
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

export function onePath(
  list: "providers" | "tours" | "bookings" | "users" | "payouts",
  id: string,
): string {
  return `${ADMIN}/${list}/${id}`;
}

export function preparePayoutPath(providerId: string): string {
  return `${ADMIN}/payouts/prepare/${providerId}`;
}
