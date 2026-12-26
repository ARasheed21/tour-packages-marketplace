import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { CalendarPlus } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError, errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Section } from "@/components/ui/section";
import { applyApiError } from "@/lib/form-errors";
import { formatDate, formatPrice, nextDay, readDay, zoneCity } from "@/lib/format";

import { addDate, type OwnDate, type OwnTour } from "../api";
import { utcToday } from "../bookings/status";
import { placesSchema, startTimeSchema } from "./date-fields";
import { optionalPrice } from "./schema";
import { useKeepDate } from "./use-keep-date";

/** Yesterday in UTC: tour days are local, and some places are a day ahead of UTC. */
function earliestDay(now: Date): string {
  return utcToday(new Date(now.getTime() - 24 * 60 * 60 * 1000));
}

/** The form for one more date. It stays open: most tours run on several days. */
export function AddDate({
  tour,
  dates,
  onAdded,
  onDone,
}: {
  tour: OwnTour;
  dates: OwnDate[];
  onAdded: () => void;
  /** Closes the form. Without it there is nothing else to look at yet. */
  onDone?: () => void;
}) {
  const keep = useKeepDate();
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const earliest = earliestDay(new Date());
  const schema = z.object({
    date: z
      .string()
      .refine((value) => readDay(value) !== null, "Choose a date.")
      .refine((value) => value >= earliestDay(new Date()), "Choose today or a later day.")
      .refine(
        (value) => !dates.some(({ date }) => date === value),
        "This tour already has this date.",
      ),
    start_time: startTimeSchema,
    capacity: placesSchema(0),
    price_per_person: optionalPrice,
  });
  const usual = tour.default_start_time ?? "09:00";
  const form = useForm<z.input<typeof schema>, unknown, z.output<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: {
      date: "",
      start_time: usual,
      capacity: tour.max_group_size?.toString() ?? "",
      price_per_person: "",
    },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ price_per_person: price, ...values }) => {
    setProblem(null);
    setAdded(null);
    try {
      const item = await addDate(tour.id, price ? { ...values, price_per_person: price } : values);
      keep(item);
      setAdded(item.date);
      onAdded();
      // Most tours run on several days, so the form is ready for the next free one.
      const taken = new Set(dates.map(({ date }) => date));
      let next = nextDay(item.date);
      while (taken.has(next)) next = nextDay(next);
      form.reset({
        date: next,
        start_time: values.start_time,
        capacity: String(values.capacity),
        price_per_person: price ?? "",
      });
    } catch (error) {
      const code = error instanceof ApiError ? error.code : null;
      if (code === "TOUR_DATE_EXISTS" || code === "DATE_IN_PAST") {
        form.setError("date", { type: "server", message: errorMessage(error) });
      } else if (code === "TIME_NOT_IN_ZONE") {
        form.setError("start_time", { type: "server", message: errorMessage(error) });
      } else {
        setProblem(
          applyApiError(error, form.setError, [
            "date",
            "start_time",
            "capacity",
            "price_per_person",
          ]),
        );
      }
      if (error instanceof ApiError && [403, 404, 409].includes(error.status)) {
        void queryClient.invalidateQueries({ queryKey: ["provider"] });
      }
    }
  });

  return (
    <Section title="Add a date">
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        <div className="grid items-start gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <FormField label="Date" error={errors.date?.message}>
            <Input
              type="date"
              min={earliest}
              autoFocus={onDone !== undefined}
              {...form.register("date")}
            />
          </FormField>
          <FormField
            label="Start time"
            hint={`On the tour's clock, ${zoneCity(tour.time_zone ?? "UTC")} time.`}
            error={errors.start_time?.message}
          >
            <Input type="time" step={60} {...form.register("start_time")} />
          </FormField>
          <FormField
            label="Places"
            hint="How many people can come on this day, in all bookings together."
            error={errors.capacity?.message}
          >
            <Input inputMode="numeric" autoComplete="off" {...form.register("capacity")} />
          </FormField>
          <FormField
            label="Price per person"
            optional
            hint={
              tour.price_per_person
                ? `Only if this date doesn't cost ${formatPrice(tour.price_per_person, tour.currency)} like the tour. In US dollars.`
                : "Only if this date doesn't cost what the tour costs. In US dollars."
            }
            error={errors.price_per_person?.message}
          >
            <Input inputMode="decimal" autoComplete="off" {...form.register("price_per_person")} />
          </FormField>
        </div>
        {problem ? <Alert tone="danger">{problem}</Alert> : null}
        <div className="flex flex-wrap items-center gap-3">
          <Button type="submit" loading={isSubmitting}>
            <CalendarPlus aria-hidden />
            Add date
          </Button>
          {onDone ? (
            <Button type="button" variant="ghost" onClick={onDone}>
              Close form
            </Button>
          ) : null}
          <p role="status" className="text-sm font-medium text-success empty:hidden">
            {added ? `${formatDate(added)} is added.` : ""}
          </p>
        </div>
      </form>
    </Section>
  );
}
