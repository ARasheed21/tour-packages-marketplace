import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import type { z } from "zod";

import { forgotPassword } from "@/auth/api";
import { prepareHumanCheck } from "@/auth/humanCheck";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";

import { AuthCard } from "./AuthCard";
import { forgotSchema } from "./schemas";

type Values = z.infer<typeof forgotSchema>;

export function ForgotPasswordPage() {
  useDocumentTitle("Forgot password");
  useEffect(prepareHumanCheck, []);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(forgotSchema),
    defaultValues: { email: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ email }) => {
    setFormError(null);
    try {
      await forgotPassword(email);
      setSentTo(email);
    } catch (error) {
      setFormError(applyApiError(error, form.setError, ["email"]));
    }
  });

  if (sentTo) {
    return (
      <AuthCard title="Check your email">
        {/* The API answers the same whether or not the account exists, and so does this page. */}
        <Alert tone="success">
          If an account exists for <strong>{sentTo}</strong>, we sent it a reset code. It can take a
          few minutes to arrive.
        </Alert>
        <Button asChild size="lg" className="mt-5 w-full">
          <Link to={`/reset-password?email=${encodeURIComponent(sentTo)}`}>I have a code</Link>
        </Button>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      title="Forgot password"
      description="Enter your account's email and we'll send you a code to set a new password."
      footer={
        <Link to="/login" className="font-semibold text-primary hover:underline">
          Back to log in
        </Link>
      }
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        {formError ? <Alert tone="danger">{formError}</Alert> : null}
        <FormField label="Email" error={errors.email?.message}>
          <Input type="email" autoComplete="email" autoFocus {...form.register("email")} />
        </FormField>
        <Button type="submit" size="lg" loading={isSubmitting} className="w-full">
          Send reset code
        </Button>
      </form>
    </AuthCard>
  );
}
