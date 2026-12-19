import { countryName, formatTravelers } from "@/lib/format";

import type { AuditEvent } from "../api";
import { listPath, onePath } from "../paths";
import { SETTING_LABEL } from "../settings/labels";

/** What an event can be about, as the API calls it, and what people call it. */
export const ENTITIES = [
  ["user", "Accounts"],
  ["provider", "Providers"],
  ["tour", "Tours"],
  ["booking", "Bookings"],
  ["review", "Reviews"],
  ["category", "Categories"],
  ["destination", "Destinations"],
  ["settings", "Settings"],
] as const;

const ACTIONS: Record<string, string> = {
  "user.logged_in": "logged in",
  "user.password_reset": "set a new password",
  "user.suspended": "suspended an account",
  "user.reactivated": "reactivated an account",
  "provider.approved": "approved a provider",
  "provider.rejected": "turned down a provider",
  "provider.suspended": "suspended a provider",
  "provider.resubmitted": "applied again as a provider",
  "provider.profile_updated": "changed a business profile",
  "tour.submitted": "sent a tour for review",
  "tour.approved": "approved a tour",
  "tour.rejected": "asked for changes to a tour",
  "tour.unpublished": "took a tour offline",
  "tour.hidden": "hid a tour",
  "tour.restored": "restored a tour",
  "tour.archived": "archived a tour",
  "tour.featured": "featured a tour",
  "tour.unfeatured": "stopped featuring a tour",
  "booking.created": "asked for places on a tour",
  "booking.accepted": "accepted a booking request",
  "booking.rejected": "declined a booking request",
  "booking.cancelled": "cancelled a booking",
  "booking.completed": "marked a booking as completed",
  "review.hidden": "hid a review",
  "review.restored": "restored a review",
  "category.created": "added a category",
  "category.updated": "changed a category",
  "destination.created": "added a destination",
  "destination.updated": "changed a destination",
  "settings.updated": "changed the platform settings",
  "announcement.published": "sent an announcement",
  "notification.sent": "sent somebody a notification",
  "notification.retried": "sent a failed email again",
  "event.retried": "retried a dead event",
};

/** Reasons that the platform gives itself. Any other reason was typed by a person. */
const REASONS: Record<string, string> = {
  no_answer: "Nobody answered in time.",
  provider_suspended: "The provider was suspended.",
  traveler_suspended: "The traveler's account was suspended.",
};

const FIELDS: Record<string, string> = {
  ...SETTING_LABEL,
  business_name: "Business name",
  contact_email: "Contact email",
  country_code: "Country",
  logo_url: "Logo address",
  slug: "Web address",
};

/** "max_group_size" becomes "Max group size", for a field without a name of its own. */
function fieldName(field: string): string {
  const words = field.replaceAll("_", " ");
  return FIELDS[field] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

function valueText(field: string, value: unknown): string {
  if (value === null || value === "") return "nothing";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (value === "active") return "in use";
  if (value === "inactive") return "not in use";
  if (field === "country_code" && typeof value === "string") return countryName(value);
  return typeof value === "string" ? value : JSON.stringify(value);
}

function change(field: string, before: unknown, after: unknown): string {
  return `${fieldName(field)}: ${valueText(field, before)}, now ${valueText(field, after)}`;
}

/** Who did what, such as "Ahmed approved a tour". */
export function eventTitle({ action, actor, metadata }: AuditEvent): string {
  if (!actor && action === "booking.rejected") return "A booking request was closed automatically";
  const text =
    action === "provider.approved" && metadata?.from === "suspended"
      ? "lifted the suspension of a provider"
      : ACTIONS[action];
  // An account that is gone has no name any more.
  const who = actor ? (actor.name ?? "Somebody") : "The platform";
  // An action that is newer than this page is still shown, the way the API calls it.
  return text ? `${who} ${text}` : `${who}: ${action}`;
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function count(ids: unknown, one: string, many: string): string | null {
  if (!Array.isArray(ids) || ids.length === 0) return null;
  return `${ids.length} ${ids.length === 1 ? one : many}`;
}

/** What else is worth reading, one line each. */
export function eventLines({ action, metadata }: AuditEvent): string[] {
  if (!metadata) return [];
  const { reason, changes, fields, business_name, name, travelers } = metadata;
  const { unpublished_tour_ids, rejected_booking_ids } = metadata;
  const lines: string[] = [];
  if (typeof reason === "string") lines.push(REASONS[reason] ?? `Reason: ${reason}`);
  if (typeof name === "string") lines.push(`Name: ${name}`);
  if (action === "booking.created" && typeof travelers === "number")
    lines.push(formatTravelers(travelers));
  const closed = [
    count(unpublished_tour_ids, "tour went offline", "tours went offline"),
    count(rejected_booking_ids, "request was closed", "requests were closed"),
  ].filter(Boolean);
  if (closed.length) lines.push(closed.join(", "));
  if (isObject(changes)) {
    for (const [field, pair] of Object.entries(changes))
      if (Array.isArray(pair)) lines.push(change(field, pair[0], pair[1]));
  }
  if (isObject(business_name))
    lines.push(change("business_name", business_name.from, business_name.to));
  if (Array.isArray(fields)) {
    const others = fields.filter((field) => field !== "business_name").map(String);
    if (others.length) lines.push(`Changed: ${others.map(fieldName).join(", ")}`);
  }
  return lines;
}

/** Where to look at the thing itself. Reviews have no page of their own. */
export function eventLink({
  entity_type: type,
  entity_id: id,
}: AuditEvent): readonly [to: string, text: string] | null {
  if (type === "settings") return [listPath("settings"), "Open the settings"];
  if (type === "category") return [listPath("categories"), "Open the categories"];
  if (type === "destination") return [listPath("destinations"), "Open the destinations"];
  if (!id) return null;
  if (type === "user") return [onePath("users", id), "Open the account"];
  if (type === "provider") return [onePath("providers", id), "Open the provider"];
  if (type === "tour") return [onePath("tours", id), "Open the tour"];
  if (type === "booking") return [onePath("bookings", id), "Open the booking"];
  return null;
}
