import type { DialogField } from "@/components/ui/action-dialog";
import { Input } from "@/components/ui/input";

import { requiredPrice } from "./schema";

/** The question for a new price, of a tour or of one date. */
export function priceField(initial: string | null): DialogField<string> {
  return {
    name: "price_per_person",
    label: "Price per person",
    hint: "In US dollars. For new bookings: those you already have keep their price.",
    initial: initial ?? "",
    schema: requiredPrice,
    input: <Input inputMode="decimal" autoComplete="off" />,
  };
}
