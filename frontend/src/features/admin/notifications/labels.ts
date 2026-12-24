import { Ban, Check, Clock, RotateCw, Send, TriangleAlert } from "lucide-react";

import type { BadgeLook } from "@/components/ui/badge";
import { slugLabel } from "@/lib/format";

import type { Attempt, Audience, Channel, DeliveryStatus } from "../api";

export const STATUSES: readonly DeliveryStatus[] = [
  "pending",
  "sending",
  "sent",
  "failed",
  "dead",
  "skipped",
];
export const STATUS_LABEL: Record<DeliveryStatus, string> = {
  pending: "Waiting",
  sending: "Sending",
  sent: "Sent",
  failed: "Will try again",
  dead: "Gave up",
  skipped: "Not sent",
};
export const STATUS_LOOK: Record<DeliveryStatus, BadgeLook> = {
  pending: { Icon: Clock, tone: "info" },
  sending: { Icon: Send, tone: "info" },
  sent: { Icon: Check, tone: "success" },
  failed: { Icon: RotateCw, tone: "danger" },
  dead: { Icon: TriangleAlert, tone: "danger" },
  skipped: { Icon: Ban, tone: "neutral" },
};

/** The ones in use. Text messages and push are only planned. */
export const CHANNELS: readonly Channel[] = ["email", "in_app"];
export const CHANNEL_LABEL: Record<Channel, string> = {
  email: "Email",
  in_app: "On the site",
  sms: "Text message",
  push: "Push",
};

/** The types of backend/app/notification_config/templates. */
export const TYPES = [
  "announcement",
  "booking_accepted",
  "booking_awaiting_payment",
  "booking_cancelled",
  "booking_completed",
  "booking_created",
  "booking_expired",
  "booking_expired_provider",
  "booking_paid",
  "booking_paid_provider",
  "booking_refund_started",
  "booking_refunded",
  "booking_rejected",
  "booking_unpaid",
  "booking_unpaid_provider",
  "payout_cancelled",
  "payout_details_changed",
  "payout_issued",
  "payout_problem_admin",
  "payout_problem_solved",
  "payout_unanswered",
  "provider_approved",
  "provider_rejected",
  "review_reminder",
  "review_submitted",
  "tour_approved",
  "tour_date_approaching",
  "tour_rejected",
] as const;

/** "booking_accepted" becomes "Booking accepted", also for a type that is newer than this page. */
export function typeLabel(type: string): string {
  return slugLabel(type.replaceAll("_", "-"));
}

const SKIPPED: Record<string, string> = {
  preference_off: "This person has turned these emails off.",
  sender_cap: "The traveler behind this already caused the most emails one person can in a day.",
  daily_cap: "This person already got the most emails we send in one day.",
  no_address: "There is no email address.",
};

export function skipText(reason: string): string {
  return SKIPPED[reason] ?? reason;
}

export const OUTCOME_LABEL: Record<Attempt["outcome"], string> = {
  sent: "Sent",
  transient: "Failed for now",
  permanent: "Refused",
  quota: "Over the daily limit",
};

/** Who an announcement goes to, as it is said in a sentence. */
export const AUDIENCES: readonly (readonly [Audience, string])[] = [
  ["all", "everyone"],
  ["travelers", "all travelers"],
  ["providers", "all providers"],
];
