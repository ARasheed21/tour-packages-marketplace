import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import type { z } from "zod";

import { resetPassword } from "@/auth/api";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";

import { AuthCard } from "./AuthCard";
import { resetSchema } from "./schemas";

type Values = z.infer<typeof resetSchema>;

export function ResetPasswordPage() {
  useDocumentTitle("Set a new password");
  const [params] = useSearchParams();
  const [done, setDone] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(resetSchema),
    // A later email can link here with the code filled in.
    defaultValues: { token: params.get("code") ?? "", new_password: "", confirm: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ token, new_password }) => {
    setFormError(null);
    try {
      await resetPassword(token, new_password);
      setDone(true);
    } catch (error) {
      setFormError(applyApiError(error, form.setError, ["token", "new_password"]));
    }
  });

  if (done) {
    return (
      <AuthCard title="Password changed">
        <Alert tone="success">
          Your new password is set, and you were signed out everywhere else. Log in with it now.
        </Alert>
        <Button asChild size="lg" className="mt-5 w-full">
          <Link to="/login">Log in</Link>
        </Button>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Set a new password"
      description="Enter the code from the email and choose a new password."
      footer={
        <Link to="/forgot-password" className="font-semibold text-primary hover:underline">
          Send me a new code
        </Link>
      }
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        {formError ? <Alert tone="danger">{formError}</Alert> : null}
        <FormField label="Reset code" error={errors.token?.message}>
          <Input autoComplete="one-time-code" spellCheck={false} {...form.register("token")} />
        </FormField>
        <FormField
          label="New password"
          hint="At least 8 characters."
          error={errors.new_password?.message}
        >
          <PasswordInput autoComplete="new-password" {...form.register("new_password")} />
        </FormField>
        <FormField label="Repeat new password" error={errors.confirm?.message}>
          <PasswordInput autoComplete="new-password" {...form.register("confirm")} />
        </FormField>
        <Button type="submit" size="lg" loading={isSubmitting} className="w-full">
          Save new password
        </Button>
      </form>
    </AuthCard>
  );
}
