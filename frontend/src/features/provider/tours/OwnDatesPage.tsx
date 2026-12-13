import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { z } from "zod";

import { ApiError, errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Section } from "@/components/ui/section";
import { LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import { applyApiError } from "@/lib/form-errors";
import { formatDate, nextDay, readDay } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { stopLoading } from "@/lib/query";

import { addDate, type OwnDate, ownDatesQuery, type OwnTour, updateDate } from "../api";
import { utcToday } from "../bookings/status";
import { providerBookingsPath } from "../paths";
import { useCanSell } from "../use-profile";
import { OwnTourFrame } from "./OwnTour";
import { datesLocked } from "./status";

const MOST_PLACES = 10_000;

/** Places on one date, as typed. Never fewer than are taken already. */
function placesSchema(taken: number) {
  return z
    .string()
    .trim()
    .refine(
      (value) => /^\d{1,5}$/.test(value) && Number(value) >= 1 && Number(value) <= MOST_PLACES,
      "Enter a number of places from 1 to 10,000.",
    )
    .transform(Number)
    .refine(
      (count) => count >= taken,
      taken === 1 ? "1 place is already taken." : `${taken} places are already taken.`,
    );
}

export function OwnDatesPage() {
  return <OwnTourFrame>{(tour) => <Dates tour={tour} />}</OwnTourFrame>;
}

function Dates({ tour }: { tour: OwnTour }) {
  useDocumentTitle(`Dates of ${tour.title}`);
  const canSell = useCanSell();
  const editable = canSell && !datesLocked(tour);
  const query = useQuery(ownDatesQuery(tour.id));

  if (query.isPending) {
    return (
      <div role="status">
        <span className="sr-only">Loading the dates</span>
        <Skeleton className="h-64 rounded-card" />
      </div>
    );
  }
  if (query.isLoadingError) {
    return (
      <LoadError
        title="The dates didn't load"
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  const today = utcToday(new Date());
  const coming = query.data.filter(({ date }) => date >= today);
  const past = query.data.filter(({ date }) => date < today).reverse();
  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="grid min-w-0 gap-6 max-lg:order-2">
        <Section title="Coming dates">
          {tour.status === "published" ? null : (
            <p className="mb-4 text-sm text-muted-foreground">
              Travelers see these dates once the tour is live.
            </p>
          )}
          {coming.length ? (
            <ul className="divide-y divide-border">
              {coming.map((date) => (
                <DateRow key={date.id} date={date} editable={editable} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted-foreground">
              No dates yet. Travelers can only book a tour that has an open date.
            </p>
          )}
        </Section>
        {past.length ? (
          <details className="rounded-card border border-border bg-surface p-5 shadow-card sm:px-6">
            <summary className="cursor-pointer rounded-control font-medium text-primary">
              Past dates ({past.length})
            </summary>
            <ul className="mt-3 divide-y divide-border">
              {past.map((date) => (
                <DateRow key={date.id} date={date} editable={false} />
              ))}
            </ul>
          </details>
        ) : null}
      </div>
      {editable ? (
        <AddDate tour={tour} dates={query.data} />
      ) : datesLocked(tour) ? (
        <Alert>The dates of this tour can't be changed any more.</Alert>
      ) : null}
    </div>
  );
}

function useKeepDate() {
  const queryClient = useQueryClient();
  return (changed: OwnDate) => {
    stopLoading(queryClient, ownDatesQuery(changed.tour_id).queryKey);
    queryClient.setQueryData(ownDatesQuery(changed.tour_id).queryKey, (old) =>
      old
        ? [...old.filter(({ id }) => id !== changed.id), changed].sort((a, b) =>
            a.date.localeCompare(b.date),
          )
        : old,
    );
    void queryClient.invalidateQueries({ queryKey: ["tours"] });
  };
}

function AddDate({ tour, dates }: { tour: OwnTour; dates: OwnDate[] }) {
  const keep = useKeepDate();
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const today = utcToday(new Date());
  const schema = z.object({
    date: z
      .string()
      .refine((value) => readDay(value) !== null, "Choose a date.")
      .refine((value) => value >= utcToday(new Date()), "Choose today or a later day.")
      .refine(
        (value) => !dates.some(({ date }) => date === value),
        "This tour already has this date.",
      ),
    capacity: placesSchema(0),
  });
  const form = useForm<z.input<typeof schema>, unknown, z.output<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { date: "", capacity: tour.max_group_size?.toString() ?? "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    setAdded(null);
    try {
      const item = await addDate(tour.id, values);
      keep(item);
      setAdded(item.date);
      // Most tours run on several days, so the form is ready for the next free one.
      const taken = new Set(dates.map(({ date }) => date));
      let next = nextDay(item.date);
      while (taken.has(next)) next = nextDay(next);
      form.reset({ date: next, capacity: String(values.capacity) });
    } catch (error) {
      const code = error instanceof ApiError ? error.code : null;
      if (code === "TOUR_DATE_EXISTS" || code === "DATE_IN_PAST") {
        form.setError("date", { type: "server", message: errorMessage(error) });
      } else {
        setProblem(applyApiError(error, form.setError, ["date", "capacity"]));
      }
      if (error instanceof ApiError && [403, 404, 409].includes(error.status)) {
        void queryClient.invalidateQueries({ queryKey: ["provider"] });
      }
    }
  });

  return (
    <Section title="Add a date">
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        <FormField label="Date" error={errors.date?.message}>
          <Input type="date" min={today} {...form.register("date")} />
        </FormField>
        <FormField
          label="Places"
          hint="How many people can come on this day, in all bookings together."
          error={errors.capacity?.message}
        >
          <Input inputMode="numeric" autoComplete="off" {...form.register("capacity")} />
        </FormField>
        {problem ? <Alert tone="danger">{problem}</Alert> : null}
        <Button type="submit" loading={isSubmitting}>
          <CalendarPlus aria-hidden />
          Add date
        </Button>
        <p role="status" className="text-sm font-medium text-success empty:hidden">
          {added ? `${formatDate(added)} is added.` : ""}
        </p>
      </form>
    </Section>
  );
}

function DateRow({ date, editable }: { date: OwnDate; editable: boolean }) {
  const keep = useKeepDate();
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["provider"] });
  const open = date.status === "open";
  const name = formatDate(date.date);
  const toggle = useMutation({
    mutationFn: () => updateDate(date.id, { status: open ? "closed" : "open" }),
    onSuccess: keep,
    onError: refresh,
  });
  const state = !open ? "Closed" : date.available_capacity > 0 ? "Open" : "Full";
  return (
    <li className="grid gap-3 py-4 first:pt-0 last:pb-0 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
      <div className="min-w-0">
        <p className={cn("font-semibold", !open && "text-muted-foreground")}>
          {name}
          <span
            className={cn(
              "ml-2.5 inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold",
              state === "Open" && "bg-success-soft text-success",
              state === "Full" && "bg-primary-soft text-primary",
              state === "Closed" && "bg-surface-muted text-muted-foreground",
            )}
          >
            {state}
          </span>
        </p>
        <div
          aria-hidden
          className="mt-2 h-1.5 max-w-60 overflow-hidden rounded-full bg-border-strong"
        >
          <div
            className="h-full rounded-full bg-accent-deep"
            style={{ width: `${Math.min(100, (date.reserved_capacity / date.capacity) * 100)}%` }}
          />
        </div>
        <p className="mt-1.5 text-sm text-muted-foreground">
          {date.reserved_capacity} of {date.capacity} places taken
          {date.reserved_capacity > 0 ? (
            <>
              {". "}
              <Link
                to={providerBookingsPath({ tour: date.tour_id, date: date.date })}
                aria-label={`Bookings on ${name}`}
                className="font-semibold text-primary underline-offset-4 hover:underline"
              >
                See bookings
              </Link>
            </>
          ) : null}
        </p>
        {toggle.isError ? (
          <p role="alert" className="mt-1.5 text-sm font-medium text-danger">
            {errorMessage(toggle.error)}
          </p>
        ) : null}
      </div>
      {editable ? (
        <div className="flex flex-wrap gap-2">
          <ActionDialog
            label="Change places"
            confirmLabel="Save places"
            button={{ size: "sm", variant: "outline", "aria-label": `Change places on ${name}` }}
            title="Change places"
            description={`${name}. ${date.reserved_capacity} places are taken, including requests that wait for your answer.`}
            field={{
              name: "capacity",
              label: "Places",
              initial: String(date.capacity),
              schema: placesSchema(date.reserved_capacity),
              input: <Input inputMode="numeric" autoComplete="off" />,
            }}
            run={async (capacity) => keep(await updateDate(date.id, { capacity }))}
            onRefused={refresh}
          />
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="text-primary"
            aria-label={open ? `Close ${name}` : `Open ${name} again`}
            title={
              open
                ? "Travelers can't ask for places on this date. Bookings you have stay."
                : "Travelers can ask for places on this date again."
            }
            // Not `disabled`, which would drop the keyboard focus.
            aria-busy={toggle.isPending || undefined}
            onClick={() => {
              if (!toggle.isPending) toggle.mutate();
            }}
          >
            {open ? "Close" : "Open again"}
          </Button>
        </div>
      ) : null}
    </li>
  );
}
