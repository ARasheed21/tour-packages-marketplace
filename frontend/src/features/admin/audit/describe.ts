import { CANCELLED_BY } from "@/features/cancellation/terms";
import { isFeature } from "@/features/tours/features";
import { countryName, formatPrice, formatTravelers } from "@/lib/format";

import type { AuditEvent } from "../api";
import { listPath, onePath } from "../paths";
import { REMOVAL_REASONS } from "../media/labels";
import { SETTING_LABEL } from "../settings/labels";

/** What an event can be about, as the API calls it, and what people call it. */
export const ENTITIES = [
  ["user", "Accounts"],
  ["provider", "Providers"],
  ["tour", "Tours"],
  ["tour_date", "Tour dates"],
  ["booking", "Bookings"],
  ["review", "Reviews"],
  ["category", "Categories"],
  ["destination", "Destinations"],
  ["cancellation_policy", "Cancellation policies"],
  ["payout", "Payouts"],
  ["settings", "Settings"],
  ["exchange_rate", "Exchange rates"],
  ["media", "Uploads"],
] as const;

const ACTIONS: Record<string, string> = {
  "user.registered": "signed up",
  "user.profile_updated": "changed their account details",
  "user.logged_in": "logged in",
  "user.password_reset": "set a new password",
  "user.suspended": "suspended an account",
  "user.reactivated": "reactivated an account",
  "provider.approved": "approved a provider",
  "provider.rejected": "turned down a provider",
  "provider.suspended": "suspended a provider",
  "provider.resubmitted": "applied again as a provider",
  "provider.profile_updated": "changed a business profile",
  "provider.online_payments_changed": "switched online payments of a provider",
  "tour.submitted": "sent a tour for review",
  "tour.approved": "approved a tour",
  "tour.rejected": "asked for changes to a tour",
  "tour.unpublished": "took a tour offline",
  "tour.hidden": "hid a tour",
  "tour.restored": "restored a tour",
  "tour.archived": "archived a tour",
  "tour.featured": "featured a tour",
  "tour.unfeatured": "stopped featuring a tour",
  "tour.policy_changed": "chose another cancellation policy for a tour",
  "tour.features_changed": "changed the features of a tour",
  "tour.price_changed": "changed the price of a tour",
  "tour_date.price_changed": "changed the price of a tour date",
  "tour_date.updated": "moved the start of a tour date",
  "booking.created": "asked for places on a tour",
  "booking.awaiting_payment": "accepted a booking request, which now waits for its payment",
  "booking.accepted": "accepted a booking request",
  "booking.rejected": "declined a booking request",
  "booking.expired": "expired a booking request",
  "booking.cancelled": "cancelled a booking",
  "booking.completed": "marked a booking as completed",
  "booking.no_show": "marked a booking as a no-show",
  "booking.corrected": "corrected how a booking ended",
  "booking.completion_held": "reported a problem with a booking",
  "booking.hold_released": "ended a problem report on a booking",
  "review.hidden": "hid a review",
  "review.restored": "restored a review",
  "category.created": "added a category",
  "category.updated": "changed a category",
  "destination.created": "added a destination",
  "destination.updated": "changed a destination",
  "cancellation_policy.created": "added a cancellation policy",
  "cancellation_policy.updated": "changed a cancellation policy",
  "payment.refund_requested": "gave money back for a booking",
  "payment.refunded": "returned a payment",
  "payment.refund_retried": "had a refund tried again",
  "payment.refund_closed": "marked a refund as returned another way",
  "payout.prepared": "prepared a payout",
  "payout.refreshed": "brought a draft payout up to date",
  "payout.issued": "sent a payout and made its receipt",
  "payout.cancelled": "cancelled a payout",
  "payout.confirmed": "confirmed that a payout arrived",
  "payout.problem_reported": "reported a problem with a payout",
  "payout.problem_solved": "answered a problem with a payout",
  "payout_details.changed": "changed the bank account for payouts",
  "payout_details.viewed": "looked at a provider's bank account",
  "exchange_rate.confirmed": "allowed an exchange rate",
  "settings.updated": "changed the platform settings",
  "announcement.published": "sent an announcement",
  "notification.sent": "sent somebody a notification",
  "notification.retried": "sent a failed email again",
  "event.retried": "retried a dead event",
  "media.removed": "removed an upload",
};

/** The codes of the reasons that the platform gives itself. What an admin typed is the note. */
const REASONS: Record<string, string> = {
  no_answer: "Nobody answered in time.",
  provider_suspended: "The provider was suspended.",
  payment_received: "The payment arrived.",
  payment_timeout: "It was not paid in time.",
  traveler_suspended: "The traveler's account was suspended.",
  provider_unavailable: "The provider is no longer available.",
  ...REMOVAL_REASONS,
};

const FIELDS: Record<string, string> = {
  ...SETTING_LABEL,
  // A setting until there were cancellation policies. Its history stays.
  cancellation_cutoff_hours: "Hours before a trip when cancelling ends",
  business_name: "Business name",
  contact_email: "Contact email",
  country_code: "Country",
  logo_media_id: "Logo",
  // From before logos were uploaded. Its history stays.
  logo_url: "Logo address",
  slug: "Web address",
  is_active: "In use",
  online_payments: "Online payments",
  is_default: "New tours start with it",
};

/** "max_group_size" becomes "Max group size", for a field without a name of its own. */
function fieldName(field: string): string {
  const words = field.replaceAll("_", " ");
  return FIELDS[field] ?? words.charAt(0).toUpperCase() + words.slice(1);
}

function valueText(type: string, field: string, value: unknown): string {
  if (field === "price_per_person") {
    if (typeof value === "string") return formatPrice(value, "USD");
    if (type === "tour_date" && value === null) return "the tour's price";
  }
  if (value === null && type === "tour" && isFeature(field)) return "not answered";
  if (value === null || value === "") return "nothing";
  if (typeof value === "boolean") return value ? "yes" : "no";
  if (typeof value !== "string") return JSON.stringify(value);
  if (field === "country_code") return countryName(value);
  if (field !== "status") return value;
  if (type === "category" || type === "destination")
    return value === "active" ? "in use" : "not in use";
  return value.replaceAll("_", " ");
}

/** What the API shows in place of a personal value. */
const HIDDEN = "[hidden]";

/** Every change of every kind of thing, such as "Status: pending → accepted". */
function describeChanges(type: string, changes: AuditEvent["changes"]): string[] {
  return Object.entries(changes ?? {}).map(([field, [before, after]]) => {
    const name = fieldName(field);
    if (after === HIDDEN) return `${name}: changed`;
    const now = valueText(type, field, after);
    // Something new had no status before.
    if (field === "status" && before === null) return `${name}: ${now}`;
    return `${name}: ${valueText(type, field, before)} → ${now}`;
  });
}

/** Who did what, such as "Ahmed approved a tour". */
export function eventTitle({ action, actor, changes, reason }: AuditEvent): string {
  if (!actor && action === "booking.rejected") return "A booking request was closed automatically";
  if (!actor && action === "booking.completed")
    return "A booking completed automatically after the trip";
  if (!actor && action === "booking.accepted") return "A booking was confirmed by its payment";
  if (!actor && action === "payment.refunded") return "A refund was sent";
  if (!actor && action === "booking.expired")
    return reason === "payment_timeout"
      ? "A booking expired because nobody paid"
      : "A booking request expired because nobody answered";
  const text =
    action === "provider.approved" && changes?.status?.[0] === "suspended"
      ? "lifted the suspension of a provider"
      : ACTIONS[action];
  // An account that is gone has no name any more.
  const who = actor ? (actor.name ?? "Somebody") : "The platform";
  // An action that is newer than this page is still shown, the way the API calls it.
  return text ? `${who} ${text}` : `${who}: ${action}`;
}

function count(found: unknown, one: string, many: string): string | null {
  const total = Array.isArray(found) ? found.length : found;
  if (typeof total !== "number" || total === 0) return null;
  return `${total} ${total === 1 ? one : many}`;
}

/** What else is worth reading, one line each. */
export function eventLines(event: AuditEvent): string[] {
  const { action, reason, note } = event;
  const { name, role, travelers, unpublished_tour_ids, rejected_booking_ids } =
    event.metadata ?? {};
  const { unpublished_tours } = event.metadata ?? {};
  const { base, quote, rate } = event.metadata ?? {};
  const { cancelled_by, rules, penalty_percent, penalty_amount } = event.metadata ?? {};
  const { refund_amount, refund_currency } = event.metadata ?? {};
  const { payout_number, payout_total, payout_currency } = event.metadata ?? {};
  const lines = describeChanges(event.entity_type, event.changes);
  if (reason) lines.push(REASONS[reason] ?? `Reason: ${reason}`);
  if (note) lines.push(`Reason (admins only): ${note}`);
  if (typeof name === "string") lines.push(`Name: ${name}`);
  if (Array.isArray(rules)) lines.push(`Penalty from hours before the start: ${rules.join(", ")}`);
  if (typeof rate === "string") lines.push(`1 ${String(base)} = ${rate} ${String(quote)}`);
  if (action === "user.registered" && typeof role === "string") lines.push(`As a ${role}`);
  if (action === "booking.created" && typeof travelers === "number")
    lines.push(formatTravelers(travelers));
  if (typeof cancelled_by === "string")
    lines.push(`Cancelled by: ${(CANCELLED_BY[cancelled_by] ?? cancelled_by).toLowerCase()}`);
  if (typeof penalty_percent === "number" && typeof penalty_amount === "string")
    lines.push(
      penalty_percent === 0 ? "Penalty: none" : `Penalty: ${penalty_amount} (${penalty_percent}%)`,
    );
  if (typeof refund_amount === "string")
    lines.push(`Refund: ${formatPrice(refund_amount, String(refund_currency))}`);
  if (typeof payout_number === "string") lines.push(`Receipt: ${payout_number}`);
  if (typeof payout_total === "string")
    lines.push(`Total: ${formatPrice(payout_total, String(payout_currency))}`);
  const closed = [
    // Entries from before December 2026 have the ids instead of the number.
    count(unpublished_tours ?? unpublished_tour_ids, "tour went offline", "tours went offline"),
    count(rejected_booking_ids, "request was closed", "requests were closed"),
  ].filter(Boolean);
  if (closed.length) lines.push(closed.join(", "));
  return lines;
}

/** Where to look at the thing itself. Reviews have no page of their own. */
export function eventLink({
  entity_type: type,
  entity_id: id,
  metadata,
}: AuditEvent): readonly [to: string, text: string] | null {
  if (type === "settings") return [listPath("settings"), "Open the settings"];
  if (type === "exchange_rate") return [listPath("settings"), "Open the settings"];
  if (type === "category") return [listPath("categories"), "Open the categories"];
  if (type === "destination") return [listPath("destinations"), "Open the destinations"];
  if (type === "cancellation_policy")
    return [listPath("cancellation-policies"), "Open the cancellation policies"];
  if (!id) return null;
  if (type === "user") return [onePath("users", id), "Open the account"];
  if (type === "provider") return [onePath("providers", id), "Open the provider"];
  if (type === "tour") return [onePath("tours", id), "Open the tour"];
  // A date has no page of its own. Older entries don't name its tour.
  if (type === "tour_date")
    return typeof metadata?.tour_id === "string"
      ? [onePath("tours", metadata.tour_id), "Open the tour"]
      : null;
  if (type === "payout") return [onePath("payouts", id), "Open the payout"];
  if (type === "booking") return [onePath("bookings", id), "Open the booking"];
  return null;
}
