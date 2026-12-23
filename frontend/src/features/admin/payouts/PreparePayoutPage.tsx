import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { LoadOne } from "@/components/ui/load-one";
import { Section } from "@/components/ui/section";
import { EmptyState } from "@/components/ui/states";
import { LineName } from "@/features/payouts/Receipt";
import { countBookings } from "@/features/payouts/state";
import { formatMoment, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { isUuid } from "@/lib/uuid";

import { forgetAll, keepOne } from "../api";
import { OneTitle, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { preparePayout, type ReadyLine, type ReadyLines, readyLinesQuery } from "./api";

/** What one provider can be paid now. Every booking is chosen until somebody takes it out. */
export function PreparePayoutPage() {
  useDocumentTitle("Prepare a payout");
  const { id = "" } = useParams();
  return (
    <div className="mx-auto max-w-3xl px-4 py-6 sm:px-6 sm:py-8">
      <BackLink to={listPath("payouts")}>Payouts</BackLink>
      {isUuid(id) ? <Loaded key={id} providerId={id} /> : <Gone />}
    </div>
  );
}

function Gone() {
  return (
    <EmptyState icon={<SearchX aria-hidden />} title="We couldn't find this provider">
      The address may be mistyped.
    </EmptyState>
  );
}

function Loaded({ providerId }: { providerId: string }) {
  return (
    <LoadOne query={useQuery(readyLinesQuery(providerId))} what="bookings" gone={<Gone />}>
      {(ready) => (
        <>
          <OneTitle title={`Pay ${ready.name}`}>
            Preparing it reserves the bookings, so that nobody pays them twice. No money moves yet.
          </OneTitle>
          {ready.items.length ? (
            <Choose ready={ready} />
          ) : (
            <EmptyState
              icon={<SearchX aria-hidden />}
              title="Nothing is ready"
              action={
                <Button asChild variant="outline">
                  <Link to={listPath("payouts", { show: "draft" })}>Look at the drafts</Link>
                </Button>
              }
            >
              Their bookings still wait, are on hold, or are in a draft already.
            </EmptyState>
          )}
        </>
      )}
    </LoadOne>
  );
}

/** Counted in cents, because 0.1 + 0.2 is not 0.3 in JavaScript. */
function sum(lines: readonly ReadyLine[]): number {
  return lines.reduce((total, { share }) => total + Math.round(Number(share) * 100), 0) / 100;
}

/** With real money, the account has to be there and settled. */
function accountProblem({ mode, payout_details: account }: ReadyLines): string | null {
  if (mode !== "live") return null;
  if (!account) return "The provider hasn't given a bank account yet, so they can't be paid.";
  if (!account.paused_until) return null;
  return `The bank account is new. They can be paid ${formatMoment(account.paused_until)}.`;
}

function Choose({ ready }: { ready: ReadyLines }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [left, setLeft] = useState<ReadonlySet<string>>(new Set());
  const isIn = (line: ReadyLine) => Number(line.share) < 0 || !left.has(line.earning_id);
  const chosen = ready.items.filter(isIn);
  const total = sum(chosen);
  const blocked = accountProblem(ready);
  const prepare = useMutation({
    mutationFn: () =>
      preparePayout(
        ready.provider_id,
        chosen.map((line) => line.earning_id),
      ),
    onSuccess: (payout) => {
      keepOne(queryClient, "payouts", payout);
      void navigate(onePath("payouts", payout.id));
    },
    onError: () => forgetAll(queryClient),
  });
  const { mode, payout_details: account, currency } = ready;
  return (
    <div className="grid gap-5">
      {mode === "test" ? (
        <Alert>
          <p>
            <span className="font-semibold">Test mode.</span> This is no real money. Don&apos;t send
            any: the receipt is for practice, and it says so.
          </p>
        </Alert>
      ) : null}
      {blocked ? <Alert tone="danger">{blocked}</Alert> : null}
      <Section title="Bookings that are ready">
        <ul className="divide-y divide-border">
          {ready.items.map((line) => (
            <Line
              key={line.earning_id}
              line={line}
              currency={currency}
              checked={isIn(line)}
              onChange={(checked) =>
                setLeft((before) => {
                  const next = new Set(before);
                  if (checked) next.delete(line.earning_id);
                  else next.add(line.earning_id);
                  return next;
                })
              }
            />
          ))}
        </ul>
        <div
          aria-live="polite"
          className="mt-4 flex flex-wrap items-baseline justify-between gap-x-4 border-t-2 border-border-strong pt-4"
        >
          <p className="font-semibold">Total for {countBookings(chosen.length)}</p>
          <p className="text-xl font-bold">{formatPrice(String(total), currency)}</p>
        </div>
      </Section>
      <p className="text-sm text-muted-foreground">
        {account ? `Bank account ending in ${account.last4}. ` : "No bank account. "}
        <TextLink to={onePath("providers", ready.provider_id)}>Open the provider</TextLink>
      </p>
      {prepare.isError ? <Alert tone="danger">{errorMessage(prepare.error)}</Alert> : null}
      {total <= 0 ? (
        <p className="text-sm">
          There is nothing to send yet: refunds took as much as these bookings bring.
        </p>
      ) : null}
      <div>
        <Button
          loading={prepare.isPending}
          disabled={total <= 0 || blocked !== null}
          onClick={() => prepare.mutate()}
        >
          Prepare payout
        </Button>
      </div>
    </div>
  );
}

function Line({
  line,
  currency,
  checked,
  onChange,
}: {
  line: ReadyLine;
  currency: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  const locked = Number(line.share) < 0;
  return (
    <li className="flex items-start gap-3 py-3 text-sm first:pt-0">
      <input
        type="checkbox"
        aria-label={`Pay ${line.tour_title}, ${formatPrice(line.share, currency)}`}
        className="mt-0.5 size-5 shrink-0 accent-primary"
        checked={checked}
        disabled={locked}
        onChange={(event) => onChange(event.target.checked)}
      />
      <div className="min-w-0 flex-1">
        <LineName line={line} to={onePath("bookings", line.booking_id)} />
        <p className="mt-0.5 text-muted-foreground">
          Paid {formatPrice(line.kept, currency)}, commission{" "}
          {formatPrice(line.commission, currency)}
        </p>
        {locked ? (
          <p className="mt-0.5">
            They were paid too much for this one after a refund, so it is part of every payout.
          </p>
        ) : null}
      </div>
      <p className="shrink-0 font-semibold">{formatPrice(line.share, currency)}</p>
    </li>
  );
}
