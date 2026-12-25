import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { LoadOne } from "@/components/ui/load-one";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { forgetAll, type Settings, settingsQuery, updateSettings } from "../api";
import { ExchangeRate } from "./ExchangeRate";
import { SETTING_LABEL } from "./labels";

/** The numbers, with what each one means and the limits of the API. */
const NUMBERS = [
  {
    name: "pending_booking_expiry_hours",
    min: 1,
    max: 720,
    hint: "A request that nobody answers then closes by itself, and its places are free again.",
  },
  {
    name: "max_open_requests_per_traveler",
    min: 1,
    max: 100,
    hint: "How many requests a traveler can have waiting for an answer at once.",
  },
  {
    name: "auto_complete_after_days",
    min: 1,
    max: 30,
    hint: "An accepted booking completes by itself this long after the trip ended, unless the provider marks a no-show or the traveler reports a problem.",
  },
  {
    name: "payment_window_hours",
    min: 1,
    max: 168,
    hint: "Counts from the moment the provider accepts, and never past the start of the tour. An unpaid booking then expires.",
  },
  {
    name: "commission_percent",
    min: 0,
    max: 50,
    hint: "What the platform keeps of a booking that is paid online. Each booking keeps the percentage it was made with.",
  },
  {
    name: "payout_wait_days",
    min: 0,
    max: 60,
    hint: "From the end of a booking that was paid online until the provider can be paid. With real payments at least 14, because Paymob needs that time to send us the money. Bookings that have ended already keep their date.",
  },
  {
    name: "max_images_per_tour",
    min: 1,
    max: 30,
    hint: "Photos that are already there stay.",
  },
] as const;
/** What is on or off, with what it means. */
const SWITCHES = [
  {
    name: "show_provider_contact_to_travelers",
    hint: "Email and phone then show on accepted and completed bookings.",
  },
  {
    name: "price_suggestions",
    hint: "On the page with their dates. A price changes only when the provider uses one.",
  },
] as const;
const FIELDS = [...NUMBERS, ...SWITCHES].map(({ name }) => name);

const wholeNumber = (min: number, max: number) =>
  z
    .string()
    .trim()
    .refine(
      (value) => /^\d+$/.test(value) && Number(value) >= min && Number(value) <= max,
      `Enter a whole number from ${min} to ${max}.`,
    )
    .transform(Number);

const schema = z.object({
  ...(Object.fromEntries(
    NUMBERS.map(({ name, min, max }) => [name, wholeNumber(min, max)]),
  ) as Record<(typeof NUMBERS)[number]["name"], ReturnType<typeof wholeNumber>>),
  show_provider_contact_to_travelers: z.boolean(),
  price_suggestions: z.boolean(),
});
type FormInput = z.input<typeof schema>;
type FormOutput = z.output<typeof schema>;

function toForm(settings: Settings): FormInput {
  return {
    pending_booking_expiry_hours: String(settings.pending_booking_expiry_hours),
    max_open_requests_per_traveler: String(settings.max_open_requests_per_traveler),
    auto_complete_after_days: String(settings.auto_complete_after_days),
    payment_window_hours: String(settings.payment_window_hours),
    commission_percent: String(settings.commission_percent),
    payout_wait_days: String(settings.payout_wait_days),
    max_images_per_tour: String(settings.max_images_per_tour),
    show_provider_contact_to_travelers: settings.show_provider_contact_to_travelers,
    price_suggestions: settings.price_suggestions,
  };
}

export function SettingsPage() {
  useDocumentTitle("Platform settings");
  return (
    <DashboardShell
      title="Platform settings"
      description="The rules for the whole marketplace. A change applies at once, also to bookings that exist already."
    >
      <LoadOne query={useQuery(settingsQuery)} what="settings" gone={null}>
        {(settings) => <SettingsForm settings={settings} />}
      </LoadOne>
      <ExchangeRate />
    </DashboardShell>
  );
}

function SettingsForm({ settings }: { settings: Settings }) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  // The button is off once everything is saved, and would drop the keyboard focus.
  const done = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (saved) done.current?.focus();
  }, [saved]);
  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(schema),
    values: toForm(settings),
    // What was typed stays when the settings are loaded again.
    resetOptions: { keepDirtyValues: true },
  });
  const { errors, isDirty, dirtyFields, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    setSaved(false);
    try {
      // Only what changed, so it can't undo a change another admin made meanwhile.
      const updated = await updateSettings(
        Object.fromEntries(
          FIELDS.filter((name) => dirtyFields[name]).map((name) => [name, values[name]]),
        ),
      );
      queryClient.setQueryData(settingsQuery.queryKey, updated);
      form.reset(toForm(updated));
      forgetAll(queryClient);
      setSaved(true);
    } catch (error) {
      setProblem(applyApiError(error, form.setError, FIELDS));
    }
  });

  return (
    <Card className="max-w-2xl p-5 sm:p-6">
      <LeaveGuard when={isDirty} />
      <form onSubmit={onSubmit} noValidate>
        <fieldset disabled={isSubmitting} className="grid gap-5">
          {NUMBERS.map(({ name, min, max, hint }) => (
            <FormField
              key={name}
              label={SETTING_LABEL[name]}
              hint={hint}
              error={errors[name]?.message}
            >
              <Input
                type="number"
                inputMode="numeric"
                min={min}
                max={max}
                step={1}
                className="max-w-40"
                {...form.register(name)}
              />
            </FormField>
          ))}
          {SWITCHES.map(({ name, hint }) => (
            <label key={name} className="flex cursor-pointer items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5 size-5 shrink-0 cursor-pointer accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
                {...form.register(name)}
              />
              <span className="text-sm">
                <span className="font-medium">{SETTING_LABEL[name]}</span>
                <span className="mt-0.5 block text-xs text-muted-foreground">{hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <div className="mt-6 grid gap-4">
          {problem ? <Alert tone="danger">{problem}</Alert> : null}
          {saved && !isDirty ? (
            <Alert ref={done} tabIndex={-1} tone="success">
              The settings are saved.
            </Alert>
          ) : null}
          <div>
            <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
              Save changes
            </Button>
          </div>
        </div>
      </form>
    </Card>
  );
}
