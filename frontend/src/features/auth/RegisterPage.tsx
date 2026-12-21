import { zodResolver } from "@hookform/resolvers/zod";
import { Briefcase, Compass } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import type { z } from "zod";

import { type RegisterInput, register as registerAccount } from "@/auth/api";
import { prepareHumanCheck } from "@/auth/humanCheck";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import { cn } from "@/lib/cn";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";

import { AuthCard } from "./AuthCard";
import { ContinueWithGoogle } from "./google/ContinueWithGoogle";
import { registerSchema } from "./schemas";

type Input = z.input<typeof registerSchema>;
type Output = z.output<typeof registerSchema>;
type AccountType = Input["account_type"];

const FIELDS = [
  "name",
  "email",
  "phone",
  "password",
  "business_name",
  "location",
  "description",
] as const;

function toPayload(values: Output): RegisterInput {
  const shared = {
    name: values.name,
    email: values.email,
    phone: values.phone,
    password: values.password,
  };
  return values.account_type === "provider"
    ? {
        account_type: "provider",
        ...shared,
        business_name: values.business_name,
        location: values.location,
        description: values.description,
      }
    : { account_type: "traveler", ...shared };
}

const TYPES: { value: AccountType; title: string; text: string; Icon: typeof Compass }[] = [
  { value: "traveler", title: "I'm travelling", text: "Find and book tours", Icon: Compass },
  { value: "provider", title: "I offer tours", text: "List your packages", Icon: Briefcase },
];

export function RegisterPage() {
  useDocumentTitle("Create an account");
  useEffect(prepareHumanCheck, []);
  const [params] = useSearchParams();
  const [formError, setFormError] = useState<string | null>(null);
  const form = useForm<Input, unknown, Output>({
    resolver: zodResolver(registerSchema),
    defaultValues: {
      account_type: params.get("as") === "provider" ? "provider" : "traveler",
      name: "",
      email: "",
      phone: "",
      password: "",
      business_name: "",
      location: "",
      description: "",
    },
  });
  const { errors, isSubmitting } = form.formState;
  const accountType = useWatch({ control: form.control, name: "account_type" });

  const onSubmit = form.handleSubmit(async (values) => {
    setFormError(null);
    try {
      await registerAccount(toPayload(values));
    } catch (error) {
      setFormError(applyApiError(error, form.setError, FIELDS));
    }
  });

  const loginHref = params.get("next")
    ? `/login?next=${encodeURIComponent(params.get("next") ?? "")}`
    : "/login";

  return (
    <AuthCard
      title="Create an account"
      description="It takes a minute. You can book tours or list your own."
      footer={
        <>
          Already have an account?{" "}
          <Link to={loginHref} className="font-semibold text-primary hover:underline">
            Log in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} noValidate className="grid gap-4">
        {formError ? <Alert tone="danger">{formError}</Alert> : null}

        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium text-foreground">Account type</legend>
          <div className="grid grid-cols-2 gap-3">
            {TYPES.map(({ value, title, text, Icon }) => (
              <label
                key={value}
                className={cn(
                  "flex cursor-pointer flex-col gap-1 rounded-card border p-3 transition-colors has-focus-visible:outline-2 has-focus-visible:outline-ring",
                  accountType === value
                    ? "border-primary bg-primary-soft"
                    : "border-border hover:border-primary/50",
                )}
              >
                <input
                  type="radio"
                  value={value}
                  className="sr-only"
                  {...form.register("account_type")}
                />
                <Icon className="size-5 text-primary" aria-hidden />
                <span className="text-sm font-semibold text-foreground">{title}</span>
                <span className="text-xs text-muted-foreground">{text}</span>
              </label>
            ))}
          </div>
        </fieldset>

        {/* Google makes traveler accounts; providers tell us about their business here. */}
        {accountType === "traveler" ? <ContinueWithGoogle context="signup" /> : null}

        <FormField label="Full name" error={errors.name?.message}>
          <Input autoComplete="name" {...form.register("name")} />
        </FormField>
        <FormField label="Email" error={errors.email?.message}>
          <Input type="email" autoComplete="email" {...form.register("email")} />
        </FormField>
        <FormField label="Phone" optional error={errors.phone?.message}>
          <Input type="tel" autoComplete="tel" {...form.register("phone")} />
        </FormField>
        <FormField label="Password" hint="At least 8 characters." error={errors.password?.message}>
          <PasswordInput autoComplete="new-password" {...form.register("password")} />
        </FormField>

        {accountType === "provider" ? (
          <>
            <FormField label="Business name" error={errors.business_name?.message}>
              <Input autoComplete="organization" {...form.register("business_name")} />
            </FormField>
            <FormField
              label="Location"
              optional
              hint="City and country"
              error={errors.location?.message}
            >
              <Input {...form.register("location")} />
            </FormField>
            <FormField label="About your business" optional error={errors.description?.message}>
              <Textarea rows={3} {...form.register("description")} />
            </FormField>
            <Alert tone="info">
              An admin reviews new providers. You can sign in right away, and list tours once you
              are approved.
            </Alert>
          </>
        ) : null}

        <Button type="submit" size="lg" loading={isSubmitting} className="w-full">
          Create account
        </Button>
      </form>
    </AuthCard>
  );
}
