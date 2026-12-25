import { useQueryClient } from "@tanstack/react-query";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Input } from "@/components/ui/input";
import { formatPrice } from "@/lib/format";

import { forgetSuggestions, type OwnTour, setLowestPrice } from "../api";
import { optionalPrice } from "./schema";

/** The price that suggestions for a tour never go below. Only the provider sees it. */
export function LowestPrice({ tour, lowest }: { tour: OwnTour; lowest: string | null }) {
  const queryClient = useQueryClient();
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-2">
      <p>
        {lowest
          ? `They never go below ${formatPrice(lowest, tour.currency)}.`
          : "You have set no lowest price for them."}
      </p>
      <ActionDialog
        label={lowest ? "Change lowest price" : "Set lowest price"}
        confirmLabel="Save lowest price"
        button={{ size: "sm", variant: "outline" }}
        title="Lowest price"
        description="Suggestions for this tour never go below it. Only you see it, and you can still choose a lower price yourself."
        field={{
          name: "lowest_price",
          label: "Lowest price per person",
          hint: "In US dollars. Leave it empty for none.",
          optional: true,
          initial: lowest ?? "",
          schema: optionalPrice,
          input: <Input inputMode="decimal" autoComplete="off" />,
        }}
        run={async (price) => {
          await setLowestPrice(tour.id, price);
          await forgetSuggestions(queryClient);
        }}
        onRefused={() => void queryClient.invalidateQueries({ queryKey: ["provider"] })}
      />
    </div>
  );
}
