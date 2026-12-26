import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle } from "lucide-react";
import { useEffect, useState } from "react";
import { type Control, useForm, type UseFormRegisterReturn, useWatch } from "react-hook-form";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { Section } from "@/components/ui/section";
import { Select } from "@/components/ui/select";
import { categoriesQuery, destinationsQuery } from "@/features/tours/api";
import { applyApiError } from "@/lib/form-errors";
import { countryName } from "@/lib/format";

import { keepTour, type OwnTour, submitTour, type TourInput, updateTour } from "../api";
import {
  NEEDED_FOR_REVIEW,
  toForm,
  TOUR_FIELDS,
  type TourField,
  type TourFormInput,
  type TourFormOutput,
  tourSchema,
} from "./schema";
import { TimeZoneSelect } from "./TimeZoneSelect";
import { TourCancellation } from "./TourCancellation";
import { TourFeatures } from "./TourFeatures";
import { PHOTOS_ID, TourPhotos } from "./TourPhotos";
import type { FeatureChoices } from "./use-feature-choices";

type Action = "save" | "send";
const FIELDS_PROBLEM = "Some fields need attention.";

/** Refusals that are about one field, whichever button was pressed. */
const FIELD_OF_CODE: Record<string, TourField> = {
  INVALID_CATEGORY: "category_id",
  INVALID_DESTINATION: "destination_id",
  INVALID_TIME_ZONE: "time_zone",
};

/**
 * The form of a tour. When the tour gets locked while something is typed, it stays as it is, so
 * the text can be copied.
 */
export function TourEditor({
  tour,
  locked,
  features,
  onUnsaved,
  onSent,
}: {
  tour: OwnTour;
  locked: boolean;
  features: FeatureChoices;
  /** Told whether something is typed that isn't saved. */
  onUnsaved: (unsaved: boolean) => void;
  onSent: () => void;
}) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<{ text: string; after: Action } | null>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState<Action | null>(null);
  const [sendingPhotos, setSendingPhotos] = useState(false);
  const form = useForm<TourFormInput, unknown, TourFormOutput>({
    resolver: zodResolver(tourSchema),
    values: toForm(tour),
    // What was typed stays when the tour is loaded again.
    resetOptions: { keepDirtyValues: true },
  });
  const { errors, isDirty, dirtyFields } = form.formState;
  useEffect(() => onUnsaved(isDirty), [isDirty, onUnsaved]);

  /** Sends only what changed, so it can't undo a change made in another tab. */
  const save = async (values: TourFormOutput): Promise<OwnTour> => {
    const changes = Object.fromEntries(
      TOUR_FIELDS.filter((name) => dirtyFields[name]).map((name) => [name, values[name]]),
    ) as TourInput;
    if (Object.keys(changes).length === 0) return tour;
    const updated = await updateTour(tour.id, changes);
    keepTour(queryClient, updated);
    form.reset(toForm(updated));
    return updated;
  };

  const explain = (error: unknown, after: Action) => {
    const field = error instanceof ApiError ? FIELD_OF_CODE[error.code] : undefined;
    const text = applyApiError(error, form.setError, TOUR_FIELDS);
    if (field) {
      form.setError(field, { type: "server", message: text ?? "" });
      void queryClient.invalidateQueries({ queryKey: ["catalog"] });
      // Once the form is enabled again.
      setTimeout(() => form.setFocus(field));
    }
    setProblem({ text: field || !text ? FIELDS_PROBLEM : text, after });
    // Our team has answered or hidden the tour meanwhile, or suspended the business. Or the last
    // photo was removed in another tab.
    if (
      error instanceof ApiError &&
      ([403, 404, 409].includes(error.status) || error.code === "TOUR_INCOMPLETE")
    ) {
      void queryClient.invalidateQueries({ queryKey: ["provider"] });
    }
  };

  const submit = (action: Action) =>
    form.handleSubmit(
      async (values) => {
        setProblem(null);
        setSaved(false);
        setBusy(action);
        try {
          const updated = await save(values);
          setSaved(true);
          if (action === "send") {
            const sent = await submitTour(updated.id);
            keepTour(queryClient, sent);
            onSent();
          }
        } catch (error) {
          explain(error, action);
        } finally {
          setBusy(null);
        }
      },
      () => {
        setSaved(false);
        setProblem({ text: FIELDS_PROBLEM, after: action });
      },
    );

  const text = (name: TourField) => ({ error: errors[name]?.message });
  return (
    <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
      <LeaveGuard
        when={isDirty || features.unsaved || sendingPhotos}
        description={
          isDirty || features.unsaved
            ? undefined
            : "Your photos are still being sent. The rest would be missing."
        }
      />
      <div className="grid min-w-0 gap-6">
        {locked ? (
          <Alert tone="danger">
            <p className="font-semibold">What you typed is not saved</p>
            <p>This tour can't be changed any more. Copy what you want to keep first.</p>
            <div className="mt-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => form.reset(toForm(tour))}
              >
                Discard what I typed
              </Button>
            </div>
          </Alert>
        ) : null}
        {tour.time_zone === "UTC" ? (
          <Alert>
            <p className="font-semibold">Check your tour's time zone</p>
            <p>
              Start times are now shown on the clock where a tour happens. We set this tour to UTC,
              because we couldn't tell its place. Choose its time zone under The trip, so travelers
              see the right hour.
            </p>
          </Alert>
        ) : null}
        <form onSubmit={submit("save")} noValidate>
          <fieldset disabled={busy !== null} className="grid min-w-0 gap-6">
            <Section title="What travelers see first">
              <div className="grid gap-4">
                <FormField label="Name of the tour" {...text("title")}>
                  <Input autoComplete="off" {...form.register("title")} />
                </FormField>
                <FormField
                  label="Short description"
                  hint="One or two sentences for the tour list, up to 300 characters."
                  {...text("short_description")}
                >
                  <Textarea rows={2} {...form.register("short_description")} />
                </FormField>
                <div className="grid items-start gap-4 sm:grid-cols-2">
                  <FormField label="Type of tour" {...text("category_id")}>
                    <CategorySelect tour={tour} registration={form.register("category_id")} />
                  </FormField>
                  <FormField label="Destination" {...text("destination_id")}>
                    <DestinationSelect tour={tour} registration={form.register("destination_id")} />
                  </FormField>
                </div>
              </div>
            </Section>

            <Section title="The trip">
              <div className="grid gap-4">
                <FormField
                  label="Full description"
                  hint="What happens, in which order, and what makes it special."
                  {...text("description")}
                >
                  <Textarea rows={9} {...form.register("description")} />
                </FormField>
                <div className="grid items-start gap-4 sm:grid-cols-2">
                  <FormField
                    label="Length in days"
                    hint="Use 1 for anything up to a day."
                    {...text("duration_days")}
                  >
                    <Input
                      inputMode="numeric"
                      autoComplete="off"
                      {...form.register("duration_days")}
                    />
                  </FormField>
                  <FormField
                    label="Largest group"
                    hint="The most people in one booking."
                    {...text("max_group_size")}
                  >
                    <Input
                      inputMode="numeric"
                      autoComplete="off"
                      {...form.register("max_group_size")}
                    />
                  </FormField>
                </div>
                <FormField
                  label="Meeting point"
                  hint="Where and when travelers meet you."
                  {...text("meeting_point")}
                >
                  <Textarea rows={2} {...form.register("meeting_point")} />
                </FormField>
                <div className="grid items-start gap-4 sm:grid-cols-2">
                  <FormField
                    label="Time zone"
                    hint="Where the tour happens. Start times are on this clock."
                    {...text("time_zone")}
                  >
                    <TimeZoneSelect
                      current={tour.time_zone}
                      registration={form.register("time_zone")}
                    />
                  </FormField>
                  <FormField
                    label="Usual start time"
                    optional
                    hint="New dates start then. 9:00 if empty. Each date can differ."
                    {...text("default_start_time")}
                  >
                    <Input type="time" step={60} {...form.register("default_start_time")} />
                  </FormField>
                </div>
              </div>
            </Section>

            <Section title="Price">
              <div className="grid gap-4">
                <FormField
                  label="Price per person, in US dollars"
                  className="sm:max-w-60"
                  {...text("price_per_person")}
                >
                  <Input
                    inputMode="decimal"
                    autoComplete="off"
                    {...form.register("price_per_person")}
                  />
                </FormField>
                <div className="grid items-start gap-4 sm:grid-cols-2">
                  <FormField
                    label="Included"
                    optional
                    hint="One thing per line, such as Hotel pickup."
                    {...text("included_items")}
                  >
                    <Textarea rows={4} {...form.register("included_items")} />
                  </FormField>
                  <FormField
                    label="Not included"
                    optional
                    hint="One thing per line, such as Tips."
                    {...text("excluded_items")}
                  >
                    <Textarea rows={4} {...form.register("excluded_items")} />
                  </FormField>
                </div>
              </div>
            </Section>
          </fieldset>

          {/* Stays on screen while the form is long. */}
          {locked ? null : (
            <div className="sticky bottom-[4.25rem] z-10 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-card border border-border-strong bg-surface p-3 pl-5 shadow-raised lg:bottom-3">
              <p role="status" className="min-w-0 flex-1 text-sm font-medium">
                {isDirty
                  ? "You have unsaved changes."
                  : saved
                    ? "All changes are saved."
                    : "Nothing to save."}
              </p>
              <Button
                type="submit"
                loading={busy === "save"}
                disabled={busy !== null || !isDirty}
                className="max-sm:px-4"
              >
                Save changes
              </Button>
            </div>
          )}
          {problem?.after === "save" && !locked ? (
            <Alert tone="danger" className="mt-4">
              {problem.text}
            </Alert>
          ) : null}
        </form>
        <TourFeatures tour={tour} choices={features} />
        <TourCancellation tour={tour} />
        <TourPhotos tour={tour} editable={!locked} onSending={setSendingPhotos} />
      </div>

      {locked ? null : (
        <ReviewPanel
          control={form.control}
          hasPhoto={tour.images.length > 0}
          onField={(field) => form.setFocus(field)}
          sending={busy === "send"}
          disabled={busy !== null}
          sendingPhotos={sendingPhotos}
          unsavedFeatures={features.unsaved}
          problem={problem?.after === "send" ? problem.text : null}
          onSend={() => void submit("send")()}
        />
      )}
    </div>
  );
}

/** Ticks off what is filled in while typing, and sends the tour once nothing is missing. */
function ReviewPanel({
  control,
  hasPhoto,
  onField,
  sending,
  disabled,
  sendingPhotos,
  unsavedFeatures,
  problem,
  onSend,
}: {
  control: Control<TourFormInput, unknown, TourFormOutput>;
  hasPhoto: boolean;
  onField: (field: TourField) => void;
  sending: boolean;
  disabled: boolean;
  sendingPhotos: boolean;
  unsavedFeatures: boolean;
  problem: string | null;
  onSend: () => void;
}) {
  const values = useWatch({ control });
  const needs = [
    ...NEEDED_FOR_REVIEW.map(({ field, label }) => ({
      label,
      done: Boolean(values[field]?.trim()),
      go: () => onField(field),
    })),
    {
      label: "At least one photo",
      done: hasPhoto,
      go: () => document.getElementById(PHOTOS_ID)?.focus(),
    },
  ];
  const missing = needs.filter(({ done }) => !done).length;
  return (
    <aside aria-label="Send for review" className="min-w-0 xl:sticky xl:top-20">
      <Card className="p-5">
        <h2 className="text-lg font-semibold">Send for review</h2>
        <p className="mt-1 text-sm text-muted-foreground" aria-live="polite">
          {sendingPhotos
            ? "Your photos are still being sent."
            : unsavedFeatures
              ? "Save your answers about features first."
              : missing === 0
                ? "Everything is there. Our team checks the tour before travelers see it."
                : missing === 1
                  ? "One thing is still missing."
                  : `${missing} things are still missing.`}
        </p>
        <ul className="mt-4 grid gap-1">
          {needs.map(({ label, done, go }) => (
            <li key={label} className="flex items-center gap-2.5 text-sm">
              {done ? (
                <CheckCircle2 className="size-5 shrink-0 text-success" aria-hidden />
              ) : (
                <Circle className="size-5 shrink-0 text-muted-foreground" aria-hidden />
              )}
              {done ? (
                <span className="py-1 text-muted-foreground">
                  {label}
                  <span className="sr-only">, done</span>
                </span>
              ) : (
                <button
                  type="button"
                  onClick={go}
                  className="rounded-control py-1 text-left font-medium text-primary underline-offset-4 hover:underline focus-visible:outline-2"
                >
                  {label}
                  <span className="sr-only">, missing</span>
                </button>
              )}
            </li>
          ))}
        </ul>
        <Button
          className="mt-5 w-full"
          loading={sending}
          disabled={disabled || sendingPhotos || unsavedFeatures || missing > 0}
          onClick={onSend}
        >
          Send for review
        </Button>
        {problem ? (
          <Alert tone="danger" className="mt-3">
            {problem}
          </Alert>
        ) : null}
        <p className="mt-3 text-sm text-muted-foreground">
          This also saves your changes. You can't change the tour while our team checks it.
        </p>
      </Card>
    </aside>
  );
}

/*
 * One list with keys: the browser forgets the choice when its <option> is replaced by another.
 * The tour's own choice is always in the list: it shows before the list has loaded, and stays
 * visible when it isn't offered any more.
 */
function CategorySelect({
  tour,
  registration,
  ...aria
}: {
  tour: OwnTour;
  registration: UseFormRegisterReturn;
}) {
  const { data = [], isSuccess } = useQuery(categoriesQuery);
  const own = tour.category;
  const options = own && !data.some(({ id }) => id === own.id) ? [own, ...data] : data;
  return (
    <Select {...aria} {...registration}>
      <option value="">{isSuccess && !data.length ? "No types yet" : "Choose a type"}</option>
      {options.map(({ id, name }) => (
        <option key={id} value={id}>
          {name}
        </option>
      ))}
    </Select>
  );
}

function DestinationSelect({
  tour,
  registration,
  ...aria
}: {
  tour: OwnTour;
  registration: UseFormRegisterReturn;
}) {
  const { data = [], isSuccess } = useQuery(destinationsQuery);
  const own = tour.destination;
  const options = own && !data.some(({ id }) => id === own.id) ? [own, ...data] : data;
  return (
    <Select {...aria} {...registration}>
      <option value="">
        {isSuccess && !data.length ? "No destinations yet" : "Choose a destination"}
      </option>
      {options.map(({ id, name, country_code }) => (
        <option key={id} value={id}>
          {name}, {countryName(country_code)}
        </option>
      ))}
    </Select>
  );
}
