import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError, errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { PasswordInput } from "@/components/ui/password-input";
import { Section } from "@/components/ui/section";
import type { Balance } from "@/features/earnings/state";
import { applyApiError } from "@/lib/form-errors";
import { formatMoment } from "@/lib/format";
import { stopLoading } from "@/lib/query";

import { useProfile } from "../use-profile";
import { balanceQuery, saveBankAccount } from "./api";
import { ibanProblem } from "./iban";

const text = (missing: string) =>
  z.string().trim().min(1, missing).max(120, "Use at most 120 characters.");
const schema = z.object({
  account_holder: text("Enter the name on the account."),
  bank_name: text("Enter the name of your bank."),
  iban: z
    .string()
    .trim()
    .superRefine((value, context) => {
      const message = ibanProblem(value);
      if (message) context.addIssue({ code: "custom", message });
    }),
  password: z.string().min(1, "Enter your password."),
});
type BankForm = z.infer<typeof schema>;
const EMPTY: BankForm = { account_holder: "", bank_name: "", iban: "", password: "" };

/** Where payouts go. What was saved can't be read again, only replaced. */
export function BankAccountSection({ balance }: { balance: Balance }) {
  const [open, setOpen] = useState(false);
  const [saved, setSaved] = useState(false);
  const done = useRef<HTMLDivElement>(null);
  // The form is gone after saving, and would drop the keyboard focus.
  useEffect(() => {
    if (saved) done.current?.focus();
  }, [saved]);
  const suspended = useProfile().approval_status === "suspended";
  const { payout_details: details, can_save_details: canSave } = balance;
  const editable = canSave && !suspended;
  return (
    <Section title="Bank account for payouts">
      <div className="grid gap-4 text-sm">
        {saved ? (
          <Alert ref={done} tabIndex={-1} tone="success">
            Your bank account is saved. We sent you an email about it.
          </Alert>
        ) : null}
        {details ? (
          <div>
            <p className="font-medium">Account ending in {details.last4}</p>
            <p className="mt-0.5 text-muted-foreground">
              Saved {formatMoment(details.changed_at)}. For your safety we never show the rest.
            </p>
            {details.paused_until ? (
              <p className="mt-2">
                Because the account is new, payouts start again {formatMoment(details.paused_until)}
                . If it wasn&apos;t you who changed it, change your password and contact us.
              </p>
            ) : null}
          </div>
        ) : (
          <p>We need it before we can pay you out.</p>
        )}
        {canSave ? null : <Alert>Bank accounts can&apos;t be saved right now.</Alert>}
        {editable && details && !open ? (
          <div>
            <Button
              variant="outline"
              onClick={() => {
                setSaved(false);
                setOpen(true);
              }}
            >
              Change bank account
            </Button>
          </div>
        ) : null}
        {editable && (open || !details) ? (
          <BankAccountForm
            onSaved={() => {
              setOpen(false);
              setSaved(true);
            }}
            onCancel={details ? () => setOpen(false) : undefined}
          />
        ) : null}
      </div>
    </Section>
  );
}

function BankAccountForm({
  onSaved,
  onCancel,
}: {
  onSaved: () => void;
  onCancel: (() => void) | undefined;
}) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<BankForm>({ resolver: zodResolver(schema), defaultValues: EMPTY });
  const { errors, isDirty, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    try {
      const updated = await saveBankAccount(values);
      stopLoading(queryClient, balanceQuery.queryKey);
      queryClient.setQueryData(balanceQuery.queryKey, updated);
      onSaved();
    } catch (error) {
      if (error instanceof ApiError && error.code === "WRONG_PASSWORD") {
        form.setError("password", { type: "server", message: errorMessage(error) });
        return;
      }
      setProblem(
        applyApiError(error, form.setError, ["account_holder", "bank_name", "iban", "password"]),
      );
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate autoComplete="off">
      <LeaveGuard when={isDirty && !isSubmitting} />
      <fieldset disabled={isSubmitting} className="grid max-w-xl gap-4">
        <FormField
          label="Account holder"
          hint="Exactly as the bank writes it."
          error={errors.account_holder?.message}
        >
          <Input {...form.register("account_holder")} />
        </FormField>
        <FormField label="Bank" error={errors.bank_name?.message}>
          <Input {...form.register("bank_name")} />
        </FormField>
        <FormField
          label="IBAN"
          hint="You find it in your bank's app or on a statement. Spaces don't matter."
          error={errors.iban?.message}
        >
          <Input autoCapitalize="characters" spellCheck={false} {...form.register("iban")} />
        </FormField>
        <FormField
          label="Your password"
          hint="The one you log in to this site with."
          error={errors.password?.message}
        >
          <PasswordInput autoComplete="current-password" {...form.register("password")} />
        </FormField>
      </fieldset>
      <p className="mt-4 max-w-prose text-muted-foreground">
        After a change we wait 3 days before the next payout, and we email you. That way nobody else
        can send your money to themselves.
      </p>
      {problem ? (
        <Alert tone="danger" className="mt-4">
          {problem}
        </Alert>
      ) : null}
      <div className="mt-4 flex flex-wrap gap-3">
        <Button type="submit" loading={isSubmitting}>
          Save bank account
        </Button>
        {onCancel ? (
          <Button variant="outline" onClick={onCancel} disabled={isSubmitting}>
            Cancel
          </Button>
        ) : null}
      </div>
    </form>
  );
}
