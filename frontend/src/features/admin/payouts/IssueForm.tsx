import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { uploadMedia } from "@/features/media/upload";
import { applyApiError } from "@/lib/form-errors";
import { formatPrice, readDay } from "@/lib/format";

import { forgetAll, keepOne } from "../api";
import { type AdminPayout, issuePayout } from "./api";

const MB = 1024 * 1024;
const PDF = "application/pdf";

/** Today where the admin is, such as "2026-12-23". */
function today(): string {
  const now = new Date();
  const two = (part: number) => String(part).padStart(2, "0");
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

const schema = z.object({
  transfer_date: z
    .string()
    .refine((day) => readDay(day) !== null, "Enter the day of the transfer.")
    .refine((day) => day <= today(), "The transfer can't be in the future."),
  bank_reference: z
    .string()
    .trim()
    .min(1, "Enter the number that your bank gave the transfer.")
    .max(120, "Use at most 120 characters."),
  proof: z
    .custom<FileList | null>()
    .refine((files) => {
      const file = files?.[0];
      return !file || file.type === PDF || file.type.startsWith("image/");
    }, "Choose a PDF or a picture.")
    .refine((files) => {
      const file = files?.[0];
      return !file || file.type !== PDF || file.size <= 5 * MB;
    }, "A PDF can have at most 5 MB."),
  already_sent: z.boolean(),
});
type IssueValues = z.infer<typeof schema>;

/** After the transfer: gives the receipt its number, and tells the provider. */
export function IssueForm({ payout, onIssued }: { payout: AdminPayout; onIssued: () => void }) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  // A file that arrived isn't sent again when the rest was refused.
  const [uploaded] = useState(() => new WeakMap<File, string>());
  const form = useForm<IssueValues>({
    resolver: zodResolver(schema),
    defaultValues: { transfer_date: today(), bank_reference: "", proof: null, already_sent: false },
  });
  const { errors, isDirty, isSubmitting } = form.formState;
  const amount = formatPrice(payout.total, payout.currency);

  const send = async (file: File): Promise<string> => {
    const known = uploaded.get(file);
    if (known) return known;
    const purpose = file.type === PDF ? "payout_proof" : "payout_proof_image";
    const { id } = await uploadMedia(file, purpose);
    uploaded.set(file, id);
    return id;
  };

  const onSubmit = form.handleSubmit(async ({ proof, already_sent, ...values }) => {
    setProblem(null);
    if (payout.change && !already_sent) {
      form.setError(
        "already_sent",
        { message: "Bring the draft up to date, or confirm that the money was sent." },
        { shouldFocus: true },
      );
      return;
    }
    try {
      const file = proof?.[0];
      const issued = await issuePayout(payout.id, {
        ...values,
        proof_id: file ? await send(file) : null,
        already_sent: payout.change !== null && already_sent,
      });
      onIssued();
      keepOne(queryClient, "payouts", issued);
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["transfer_date", "bank_reference"]));
      if (error instanceof ApiError && [404, 409].includes(error.status)) forgetAll(queryClient);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate autoComplete="off">
      <LeaveGuard when={isDirty && !isSubmitting} />
      <fieldset disabled={isSubmitting} className="grid max-w-xl gap-4">
        <FormField label="Day of the transfer" error={errors.transfer_date?.message}>
          <Input type="date" max={today()} {...form.register("transfer_date")} />
        </FormField>
        <FormField
          label="Bank reference"
          hint="Your bank shows it after the transfer. The provider can look for it."
          error={errors.bank_reference?.message}
        >
          <Input {...form.register("bank_reference")} />
        </FormField>
        <FormField
          label="The bank's confirmation"
          optional
          hint="A PDF or a screenshot. The provider can open it, so check what else it shows."
          error={errors.proof?.message}
        >
          <Input
            type="file"
            accept="application/pdf,image/jpeg,image/png,image/webp"
            className="py-2.5"
            {...form.register("proof")}
          />
        </FormField>
        {payout.change ? (
          <div className="grid gap-1.5 text-sm">
            <label className="flex items-start gap-3">
              <input
                type="checkbox"
                className="mt-0.5 size-5 shrink-0 accent-primary"
                aria-invalid={errors.already_sent ? true : undefined}
                {...form.register("already_sent")}
              />
              <span>
                The bank has already sent {amount}. Make the receipt for that, and correct the
                difference in the next payout.
              </span>
            </label>
            {errors.already_sent ? (
              <p role="alert" className="text-xs font-medium text-danger">
                {errors.already_sent.message}
              </p>
            ) : null}
          </div>
        ) : null}
      </fieldset>
      {problem ? (
        <Alert tone="danger" className="mt-4">
          {problem}
        </Alert>
      ) : null}
      <p className="mt-4 max-w-prose text-sm text-muted-foreground">
        The provider gets an email. A receipt can&apos;t be changed afterwards, only cancelled.
      </p>
      <Button type="submit" className="mt-4" loading={isSubmitting}>
        Make the receipt for {amount}
      </Button>
    </form>
  );
}
