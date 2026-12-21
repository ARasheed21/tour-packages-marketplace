import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { useAuth } from "@/auth/AuthContext";
import { updateMe } from "@/auth/api";
import type { User } from "@/auth/session";
import { profileSchema } from "@/features/auth/schemas";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { Sessions } from "./security/Sessions";
import { SignInMethods } from "./security/SignInMethods";

type Input = z.input<typeof profileSchema>;
type Output = z.output<typeof profileSchema>;

const ROLE_LABEL: Record<User["role"], string> = {
  traveler: "Traveler",
  provider: "Provider",
  admin: "Admin",
};

const memberSince = new Intl.DateTimeFormat("en", { dateStyle: "long", timeZone: "UTC" });

function Detail({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs font-medium text-muted-foreground">{label}</dt>
      <dd className="mt-0.5 text-sm font-medium break-all text-foreground">{value}</dd>
    </div>
  );
}

function ProfileForm({ user }: { user: User }) {
  const { setUser } = useAuth();
  const form = useForm<Input, unknown, Output>({
    resolver: zodResolver(profileSchema),
    defaultValues: { name: user.name, phone: user.phone ?? "" },
  });
  const { errors, isDirty } = form.formState;

  const mutation = useMutation({
    mutationFn: updateMe,
    onSuccess: (updated) => {
      setUser(updated);
      form.reset({ name: updated.name, phone: updated.phone ?? "" });
    },
  });
  const formError = mutation.error
    ? applyApiError(mutation.error, form.setError, ["name", "phone"])
    : null;

  // The button is off once everything is saved, and would drop the keyboard focus.
  const done = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (mutation.isSuccess) done.current?.focus();
  }, [mutation.isSuccess]);

  const onSubmit = form.handleSubmit((values) => {
    mutation.reset();
    mutation.mutate(values);
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {formError ? <Alert tone="danger">{formError}</Alert> : null}
      {mutation.isSuccess && !isDirty ? (
        <Alert ref={done} tabIndex={-1} tone="success">
          Your profile is saved.
        </Alert>
      ) : null}
      <FormField label="Full name" error={errors.name?.message}>
        <Input autoComplete="name" {...form.register("name")} />
      </FormField>
      <FormField
        label="Phone"
        optional
        hint="Providers see it on your bookings."
        error={errors.phone?.message}
      >
        <Input type="tel" autoComplete="tel" {...form.register("phone")} />
      </FormField>
      <div>
        <Button type="submit" loading={mutation.isPending} disabled={!isDirty}>
          Save changes
        </Button>
      </div>
    </form>
  );
}

export function ProfilePage() {
  useDocumentTitle("My profile");
  const { user } = useAuth();
  if (!user) return null;

  return (
    <DashboardShell title="My profile" description="The details other people see on your bookings.">
      <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
        <Card className="p-6">
          <h2 className="mb-4 text-lg font-semibold">Personal details</h2>
          <ProfileForm key={user.id} user={user} />
        </Card>
        <Card className="h-fit p-6">
          <h2 className="mb-4 text-lg font-semibold">Account</h2>
          <dl className="grid gap-4">
            <Detail label="Email" value={user.email} />
            <Detail label="Account type" value={ROLE_LABEL[user.role]} />
            {user.provider ? <Detail label="Business" value={user.provider.business_name} /> : null}
            <Detail label="Member since" value={memberSince.format(new Date(user.created_at))} />
          </dl>
        </Card>
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-[1fr_320px]">
        <Sessions />
        <SignInMethods />
      </div>
    </DashboardShell>
  );
}
