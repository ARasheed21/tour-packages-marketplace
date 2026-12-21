import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import type { z } from "zod";

import { login } from "@/auth/api";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";

import { AuthCard } from "./AuthCard";
import { ContinueWithGoogle } from "./google/ContinueWithGoogle";
import { loginSchema } from "./schemas";

type Values = z.infer<typeof loginSchema>;

export function LoginPage() {
  useDocumentTitle("Log in");
  const [params] = useSearchParams();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Values>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      // On success the session changes and the page guard sends the person on.
      await login(values);
    } catch (error) {
      setFormError(applyApiError(error, form.setError, ["email", "password"]));
    }
  });

  const registerHref = params.get("next")
    ? `/register?next=${encodeURIComponent(params.get("next") ?? "")}`
    : "/register";

  return (
    <AuthCard
      title="Log in"
      description="Welcome back. Log in to manage your trips and bookings."
      footer={
        <>
          New here?{" "}
          <Link to={registerHref} className="font-semibold text-primary hover:underline">
            Create an account
          </Link>
        </>
      }
    >
      <ContinueWithGoogle context="signin" />
      <form onSubmit={onSubmit} noValidate className="mt-4 grid gap-4">
        {formError ? <Alert tone="danger">{formError}</Alert> : null}
        <FormField label="Email" error={errors.email?.message}>
          <Input type="email" autoComplete="email" autoFocus {...form.register("email")} />
        </FormField>
        <FormField label="Password" error={errors.password?.message}>
          <PasswordInput autoComplete="current-password" {...form.register("password")} />
        </FormField>
        <div className="-mt-1 text-right">
          <Link to="/forgot-password" className="text-sm font-medium text-primary hover:underline">
            Forgot password?
          </Link>
        </div>
        <Button type="submit" size="lg" loading={isSubmitting} className="w-full">
          Log in
        </Button>
      </form>
    </AuthCard>
  );
}
