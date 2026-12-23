import { Ban, CircleCheck, FilePen, Send, TriangleAlert } from "lucide-react";

import type { components } from "@/api/schema";
import type { BadgeLook } from "@/components/ui/badge";

type Schemas = components["schemas"];
export type Receipt = Schemas["ReceiptOut"];
export type ReceiptLine = Schemas["ReceiptLineOut"];
export type PayoutRow = Schemas["PayoutRow"];
export type PayoutStatus = Schemas["PayoutStatus"];

export const PAYOUT_STATUS: Record<PayoutStatus, { label: string; look: BadgeLook }> = {
  draft: { label: "Draft", look: { Icon: FilePen, tone: "neutral" } },
  issued: { label: "Sent", look: { Icon: Send, tone: "info" } },
  confirmed: { label: "Arrived", look: { Icon: CircleCheck, tone: "success" } },
  problem: { label: "Problem reported", look: { Icon: TriangleAlert, tone: "danger" } },
  cancelled: { label: "Cancelled", look: { Icon: Ban, tone: "neutral" } },
};

export function payoutTitle({ number }: { number: string | null }): string {
  return number ? `Payout ${number}` : "Draft payout";
}

/** The end of a booking's long number: enough to tell it apart, and short enough to read out. */
export function bookingRef(id: string): string {
  return id.replaceAll("-", "").slice(-8).toUpperCase();
}

const OUTCOME: Record<string, string> = {
  completed: "Completed",
  no_show: "No-show",
  cancelled: "Cancelled late",
};

export function outcomeText(outcome: string): string {
  return OUTCOME[outcome] ?? "Ended";
}

export function countBookings(count: number): string {
  return count === 1 ? "1 booking" : `${count} bookings`;
}
/** The links in a receipt to the bank's confirmation last 10 minutes, so it is loaded again. */
export const PROOF_REFRESH_MS = 8 * 60_000;
