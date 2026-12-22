import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { formatDate } from "@/lib/format";

import { confirmExchangeRate, type ExchangeRates, exchangeRatesQuery } from "../api";

type Rate = NonNullable<ExchangeRates["current"]>;

function text({ base, quote, rate, day }: Rate): string {
  return `1 ${base} = ${Number(rate)} ${quote}, from ${formatDate(day)}`;
}

/** The rate that online payments use. Nothing until payments have been on. */
export function ExchangeRate() {
  const id = useId();
  const queryClient = useQueryClient();
  const { data } = useQuery(exchangeRatesQuery);
  const confirm = useMutation({
    mutationFn: confirmExchangeRate,
    onSuccess: (rates) => queryClient.setQueryData(exchangeRatesQuery.queryKey, rates),
  });
  if (!data?.current && !data?.held) return null;
  const { current, held, usable } = data;
  return (
    <section aria-labelledby={id} className="mt-6 max-w-2xl">
      <Card className="grid gap-4 p-5 sm:p-6">
        <div>
          <h2 id={id} className="text-lg font-semibold">
            Exchange rate for online payments
          </h2>
          <p className="mt-1">{current ? text(current) : "There is none yet."}</p>
          <p className="mt-1 text-sm text-muted-foreground">
            A new one is fetched about once a day.{" "}
            <a
              className="text-primary underline underline-offset-4"
              href="https://www.exchangerate-api.com"
              rel="noreferrer"
            >
              Rates by Exchange Rate API
            </a>
          </p>
        </div>
        {usable ? null : (
          <Alert tone="danger">
            This rate is more than 3 days old, so nobody can start a payment now.
          </Alert>
        )}
        {held ? (
          <Alert>
            <p>
              The newest rate is more than 20% away from the last one, so it isn&apos;t used yet:{" "}
              <span className="font-semibold">{text(held)}</span>. Compare it with your bank, and
              confirm it if it is right.
            </p>
            <div className="mt-2">
              <Button size="sm" loading={confirm.isPending} onClick={() => confirm.mutate(held.id)}>
                Use this rate
              </Button>
            </div>
          </Alert>
        ) : null}
        {confirm.isError ? (
          <Alert tone="danger">The rate wasn&apos;t confirmed. Please try again.</Alert>
        ) : null}
      </Card>
    </section>
  );
}
