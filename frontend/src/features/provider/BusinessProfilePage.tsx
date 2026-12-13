import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { email, optionalText, phone } from "@/features/auth/schemas";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { keepProfile, type Profile, type ProfileInput, updateProfile } from "./api";
import { ApprovalNotice } from "./components/ApprovalNotice";
import { useProfile } from "./use-profile";

const schema = z.object({
  business_name: z
    .string()
    .trim()
    .min(1, "Enter your business name.")
    .max(160, "Use at most 160 characters."),
  description: optionalText(5000),
  location: optionalText(160),
  contact_email: z
    .string()
    .trim()
    .transform((value) => value || null)
    .pipe(email.nullable()),
  phone,
  logo_url: z
    .string()
    .trim()
    .max(1024, "Use at most 1024 characters.")
    .refine(
      (value) => value === "" || (value.startsWith("https://") && URL.canParse(value)),
      "Enter an address that starts with https://",
    )
    .transform((value) => value || null),
});
type FormInput = z.input<typeof schema>;
type FormOutput = z.output<typeof schema>;
const FIELDS = [
  "business_name",
  "description",
  "location",
  "contact_email",
  "phone",
  "logo_url",
] as const;

function toForm(profile: Profile): FormInput {
  return {
    business_name: profile.business_name,
    description: profile.description ?? "",
    location: profile.location ?? "",
    contact_email: profile.contact_email ?? "",
    phone: profile.phone ?? "",
    logo_url: profile.logo_url ?? "",
  };
}

export function BusinessProfilePage() {
  useDocumentTitle("Business profile");
  const profile = useProfile();
  return (
    <DashboardShell
      title="Business profile"
      description="Travelers see your business name, location, description and logo on your tours."
    >
      <div className="grid max-w-3xl gap-6">
        <ApprovalNotice profile={profile} />
        <ProfileForm key={profile.id} profile={profile} />
      </div>
    </DashboardShell>
  );
}

function ProfileForm({ profile }: { profile: Profile }) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  // The button is off once everything is saved, and would drop the keyboard focus.
  const done = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (saved) done.current?.focus();
  }, [saved]);
  const locked = profile.approval_status === "suspended";
  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(schema),
    values: toForm(profile),
    // What was typed stays when the profile is loaded again.
    resetOptions: { keepDirtyValues: true },
  });
  const { errors, isDirty, dirtyFields, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    setSaved(false);
    try {
      // Only what changed, so it can't undo a change made in another tab.
      const changes = Object.fromEntries(
        FIELDS.filter((name) => dirtyFields[name]).map((name) => [name, values[name]]),
      ) as ProfileInput;
      const updated = await updateProfile(changes);
      keepProfile(queryClient, updated);
      form.reset(toForm(updated));
      setSaved(true);
    } catch (error) {
      setProblem(applyApiError(error, form.setError, FIELDS));
    }
  });

  return (
    <Card className="p-5 sm:p-6">
      <LeaveGuard when={isDirty} />
      <form onSubmit={onSubmit} noValidate>
        <fieldset disabled={locked || isSubmitting} className="grid gap-4">
          <FormField label="Business name" error={errors.business_name?.message}>
            <Input autoComplete="organization" {...form.register("business_name")} />
          </FormField>
          <FormField
            label="About your business"
            optional
            hint="Who you are, what you know best, and how long you have been doing it."
            error={errors.description?.message}
          >
            <Textarea rows={5} {...form.register("description")} />
          </FormField>
          <FormField
            label="Location"
            optional
            hint="For example Luxor, Egypt."
            error={errors.location?.message}
          >
            <Input {...form.register("location")} />
          </FormField>
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <FormField label="Contact email" optional error={errors.contact_email?.message}>
              <Input type="email" autoComplete="email" {...form.register("contact_email")} />
            </FormField>
            <FormField label="Phone" optional error={errors.phone?.message}>
              <Input type="tel" autoComplete="tel" {...form.register("phone")} />
            </FormField>
          </div>
          <FormField
            label="Logo address"
            optional
            hint="The web address of your logo, such as https://example.com/logo.png."
            error={errors.logo_url?.message}
          >
            <Input type="url" inputMode="url" {...form.register("logo_url")} />
          </FormField>
        </fieldset>
        <div className="mt-5 grid gap-4">
          {problem ? <Alert tone="danger">{problem}</Alert> : null}
          {saved && !isDirty ? (
            <Alert ref={done} tabIndex={-1} tone="success">
              Your business profile is saved.
            </Alert>
          ) : null}
          {locked ? null : (
            <div>
              <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
                Save changes
              </Button>
            </div>
          )}
        </div>
      </form>
    </Card>
  );
}
