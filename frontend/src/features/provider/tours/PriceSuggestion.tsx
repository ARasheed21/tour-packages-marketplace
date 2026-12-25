import { useMutation, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { z } from "zod";

import { ApiError, errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { formatPrice } from "@/lib/format";

import {
  applySuggestion,
  type DatePrice,
  type DismissReason,
  dismissSuggestion,
  forgetSuggestions,
  type OwnDate,
} from "../api";
import { LowerPrice } from "./TourPrice";

const REASONS: Record<DismissReason, string> = {
  too_high: "The price is too high",
  too_low: "The price is too low",
  wrong_time: "Not at this time",
  other: "Another reason",
};
const reasonSchema = z
  .string()
  .transform((value) => (value in REASONS ? (value as DismissReason) : null));

interface Props {
  /** The date as people read it, for the names of the buttons. */
  name: string;
  /** Null while there is no answer: it is loading, or failed. */
  item: DatePrice | null;
  /** What the date costs on the page now. */
  price: string | null;
  currency: string;
  /** Whether this price is lower, on a date where travelers have places already. */
  lowers: (price: string) => boolean;
  /** Puts the changed date on the page. */
  onUsed: (date: OwnDate) => void;
}

/** The suggested price of one date with its reasons, or why there is none. */
export function PriceSuggestion({ name, item, price, currency, lowers, onUsed }: Props) {
  const queryClient = useQueryClient();
  const [done, setDone] = useState<string | null>(null);
  // The button that was pressed goes away, and would drop the keyboard focus.
  const box = useRef<HTMLDivElement>(null);
  const focusBox = () => box.current?.focus();
  useEffect(() => {
    if (done) focusBox();
  }, [done]);

  // Refused: things are not as this page shows them.
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["provider"] });
  const accept = async ({ id, suggested_price }: { id: string; suggested_price: string }) => {
    setDone(null);
    onUsed(await applySuggestion(id));
    setDone(`The price is now ${formatPrice(suggested_price, currency)}.`);
  };
  const use = useMutation({
    mutationFn: accept,
    onError: (error) => {
      if (error instanceof ApiError && [403, 404, 409].includes(error.status)) refresh();
    },
  });

  // After a price change the old answer stays until the new one is here. It is not for this price.
  const suggestion =
    item?.suggestion && Number(item.suggestion.current_price) === Number(price)
      ? item.suggestion
      : null;
  let content: ReactNode = null;
  if (suggestion) {
    const amount = formatPrice(suggestion.suggested_price, currency);
    const label = `Use ${amount}`;
    const cut = lowers(suggestion.suggested_price);
    content = (
      <div className="grid gap-2 rounded-button bg-surface-muted p-3">
        <p>
          <span className="font-semibold">Suggested price: {amount}</span>{" "}
          <span className="text-muted-foreground">
            {suggestion.evidence === "good" ? "Good evidence" : "Limited evidence"}
          </span>
        </p>
        <ul className="grid gap-0.5">
          {suggestion.reasons.map(({ code, message }) => (
            <li key={code}>{message}</li>
          ))}
        </ul>
        <div className="flex flex-wrap gap-2">
          <ActionDialog
            label={label}
            button={{ size: "sm", variant: "primary", "aria-label": `${label} on ${name}` }}
            offered={cut}
            title={`Lower the price to ${amount}?`}
            description={`${name}. Only this date gets the new price. Bookings you already have keep theirs.`}
            notice={<LowerPrice />}
            run={() => accept(suggestion)}
            onRefused={refresh}
            onClosed={focusBox}
          />
          {cut ? null : (
            <Button
              type="button"
              size="sm"
              aria-label={`${label} on ${name}`}
              // Not `disabled`, which would drop the keyboard focus.
              aria-busy={use.isPending || undefined}
              onClick={() => {
                if (!use.isPending) use.mutate(suggestion);
              }}
            >
              {label}
            </Button>
          )}
          <ActionDialog
            label="Dismiss"
            button={{
              size: "sm",
              variant: "ghost",
              className: "text-primary",
              "aria-label": `Dismiss the suggestion for ${name}`,
            }}
            title="Dismiss this suggestion?"
            description={`${name}. The price stays as it is, and you won't see a change in this direction for this date for 14 days.`}
            field={{
              name: "reason",
              label: "Why?",
              optional: true,
              initial: "",
              schema: reasonSchema,
              input: (
                <Select>
                  <option value="">No answer</option>
                  {Object.entries(REASONS).map(([value, text]) => (
                    <option key={value} value={value}>
                      {text}
                    </option>
                  ))}
                </Select>
              ),
            }}
            run={async (reason) => {
              await dismissSuggestion(suggestion.id, reason);
              await forgetSuggestions(queryClient);
            }}
            onRefused={refresh}
            onClosed={focusBox}
          />
        </div>
      </div>
    );
  } else if (item?.none) {
    content = <p className="text-muted-foreground">No price suggestion. {item.none.message}</p>;
  }
  return (
    <div ref={box} tabIndex={-1} className="mt-3 grid max-w-prose gap-2 text-sm empty:hidden">
      {use.isError ? (
        <p role="alert" className="font-medium text-danger">
          {errorMessage(use.error)}
        </p>
      ) : null}
      {done ? (
        <p role="status" className="font-medium text-success">
          {done}
        </p>
      ) : null}
      {content}
    </div>
  );
}
