import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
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
import { DISMISS_REASON } from "./dismiss-reasons";
import { LowerPrice } from "./TourPrice";

const reasonSchema = z
  .string()
  .transform((value) => (value in DISMISS_REASON ? (value as DismissReason) : null));

type Suggestion = NonNullable<DatePrice["suggestion"]>;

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
    setDone(suggested_price);
  };
  const use = useMutation({
    mutationFn: accept,
    onError: (error) => {
      if (error instanceof ApiError && [403, 404, 409].includes(error.status)) {
        focusBox();
        refresh();
      }
    },
  });

  // After a price change the old answer stays until the new one is here. It is not for this price.
  const suggestion =
    item?.suggestion && Number(item.suggestion.current_price) === Number(price)
      ? item.suggestion
      : null;
  // A window can be open when its suggestion goes away. It stays, to explain that.
  const [last, setLast] = useState(suggestion);
  if (suggestion && suggestion !== last) setLast(suggestion);
  const shown = suggestion ?? last;
  const isNow = done !== null && Number(done) === Number(price);
  return (
    <div ref={box} tabIndex={-1} className="grid max-w-prose gap-2 text-sm empty:hidden">
      {use.isError ? (
        <p role="alert" className="font-medium text-danger">
          {errorMessage(use.error)}
        </p>
      ) : null}
      {isNow ? (
        <p role="status" className="font-medium text-success">
          The price is now {formatPrice(done, currency)}.
        </p>
      ) : null}
      {!suggestion && item?.none ? (
        <p className="text-xs text-muted-foreground">No price suggestion. {item.none.message}</p>
      ) : null}
      {shown ? (
        <Offer
          name={name}
          suggestion={shown}
          open={suggestion !== null}
          currency={currency}
          cut={lowers(shown.suggested_price)}
          using={use.isPending}
          onUse={() => {
            if (!use.isPending) use.mutate(shown);
          }}
          accept={() => accept(shown)}
          dismiss={async (reason) => {
            await dismissSuggestion(shown.id, reason);
            use.reset();
            await forgetSuggestions(queryClient);
          }}
          onRefused={refresh}
          onClosed={focusBox}
        />
      ) : null}
    </div>
  );
}

interface OfferProps {
  name: string;
  suggestion: Suggestion;
  /** Whether it can still be answered. When not, only a window that is open stays. */
  open: boolean;
  currency: string;
  /** Whether it lowers the price for travelers who have places. */
  cut: boolean;
  using: boolean;
  onUse: () => void;
  accept: () => Promise<void>;
  dismiss: (reason: DismissReason | null) => Promise<void>;
  onRefused: () => void;
  onClosed: () => void;
}

function Offer({ name, suggestion, open, currency, cut, using, onUse, ...answers }: OfferProps) {
  const amount = formatPrice(suggestion.suggested_price, currency);
  const label = `Use ${amount}`;
  // A new suggestion starts folded again.
  const [explained, setExplained] = useState<string | null>(null);
  const why = explained === suggestion.id;
  const reasons = useId();
  return (
    <div className={open ? "grid gap-2 rounded-button bg-band px-3 py-2" : "hidden"}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        {open ? <p className="font-semibold">Suggested price: {amount}</p> : null}
        <ActionDialog
          label={label}
          button={{ size: "sm", variant: "primary", "aria-label": `${label} on ${name}` }}
          offered={open && cut}
          title={`Lower the price to ${amount}?`}
          description={`${name}. Only this date gets the new price. Bookings you already have keep theirs.`}
          notice={<LowerPrice />}
          run={answers.accept}
          onRefused={answers.onRefused}
          onClosed={answers.onClosed}
        />
        {open && !cut ? (
          <Button
            type="button"
            size="sm"
            aria-label={`${label} on ${name}`}
            // Not `disabled`, which would drop the keyboard focus.
            aria-busy={using || undefined}
            onClick={onUse}
          >
            {label}
          </Button>
        ) : null}
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="px-2 text-primary"
          aria-label={`Why ${amount} on ${name}?`}
          aria-expanded={why}
          aria-controls={reasons}
          onClick={() => setExplained(why ? null : suggestion.id)}
        >
          Why?
        </Button>
      </div>
      <div id={reasons} hidden={!why}>
        <p className="text-muted-foreground">
          {suggestion.evidence === "good" ? "Good evidence" : "Limited evidence"}
        </p>
        <ul className="mt-1 mb-2 grid gap-0.5">
          {suggestion.reasons.map(({ code, message }) => (
            <li key={code}>{message}</li>
          ))}
        </ul>
        <ActionDialog
          label="Dismiss"
          button={{
            size: "sm",
            variant: "ghost",
            className: "-ml-3 text-primary",
            "aria-label": `Dismiss the suggestion for ${name}`,
          }}
          offered={open}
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
                {Object.entries(DISMISS_REASON).map(([value, text]) => (
                  <option key={value} value={value}>
                    {text}
                  </option>
                ))}
              </Select>
            ),
          }}
          run={answers.dismiss}
          onRefused={answers.onRefused}
          onClosed={answers.onClosed}
        />
      </div>
    </div>
  );
}
