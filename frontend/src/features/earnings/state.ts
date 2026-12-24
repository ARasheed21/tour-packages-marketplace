import { Banknote, CircleCheck, Clock, type LucideIcon, TriangleAlert } from "lucide-react";

import type { components } from "@/api/schema";
import type { BadgeLook } from "@/components/ui/badge";
import { formatDays } from "@/lib/format";

type Schemas = components["schemas"];
export type Balance = Schemas["BalanceOut"];
export type BankAccount = Schemas["BankAccountOut"];
export type BankAccountInput = Schemas["PayoutDetailsSave"];
export type Earning = Schemas["ProviderEarningOut"];
export type EarningState = Schemas["EarningState"];

const look = (Icon: LucideIcon, tone: BadgeLook["tone"]): BadgeLook => ({ Icon, tone });

export const EARNING_STATE: Record<EarningState, { label: string; look: BadgeLook }> = {
  waiting: { label: "Waiting", look: look(Clock, "info") },
  on_hold: { label: "On hold", look: look(TriangleAlert, "danger") },
  ready: { label: "Ready for payout", look: look(CircleCheck, "success") },
  paid_out: { label: "Paid out", look: look(Banknote, "done") },
};
export const EARNING_STATES = Object.keys(EARNING_STATE) as EarningState[];

export function waitText(days: number): string {
  return days === 0
    ? "The money of a booking is ready for payout as soon as the booking ends."
    : `The money of a booking is ready for payout ${formatDays(days)} after the booking ends. The payment company needs this time to send it to us.`;
}
