import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { applyApiError } from "@/lib/form-errors";
import { formatPrice } from "@/lib/format";

import { type AdminPayment, forgetAll, keepBookingPayment, refundPayment } from "../api";

interface Props {
  bookingId: string;
  payment: AdminPayment;
  /** Takes the keyboard focus when nothing is left, so the button is gone. */
  onClosed: () => void;
}

/** Gives back more than the cancellation policy does. */
export function RefundPayment(props: Props) {
  const [open, setOpen] = useState(false);
  // Closing the window would not stop an answer that is on its way.
  const [sending, setSending] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const { payment, onClosed } = props;
  return (
    <>
      {Number(payment.left) > 0 ? (
        <Button ref={trigger} type="button" variant="outline" onClick={() => setOpen(true)}>
          Refund
        </Button>
      ) : null}
      <Modal
        open={open}
        onOpenChange={(next) => {
          if (!sending) setOpen(next);
        }}
        onClosed={() => (trigger.current ? trigger.current.focus() : onClosed())}
        title="Refund this payment?"
        description="The money goes to the card or wallet the traveler paid with, and they get an email. This can't be undone. The booking itself stays as it is."
      >
        <RefundForm {...props} onSending={setSending} onDone={() => setOpen(false)} />
      </Modal>
    </>
  );
}

function schema(left: string) {
  return z.object({
    amount: z
      .string()
      .trim()
      .regex(/^\d{1,12}(\.\d{1,2})?$/, "Enter an amount, such as 250 or 99.50.")
      .refine((amount) => Number(amount) > 0, "Enter more than 0.")
      .refine((amount) => Number(amount) <= Number(left), "That is more than what is left."),
    reason: z
      .string()
      .trim()
      .min(1, "Write why it is refunded.")
      .max(1000, "Use at most 1000 characters."),
  });
}

function RefundForm({
  bookingId,
  payment,
  onSending,
  onDone,
}: Props & { onSending: (sending: boolean) => void; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const { left } = payment;
  const form = useForm({
    resolver: zodResolver(schema(left)),
    defaultValues: { amount: "", reason: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    onSending(true);
    try {
      keepBookingPayment(
        queryClient,
        bookingId,
        await refundPayment(payment.id, { ...values, left }),
      );
      onDone();
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["amount", "reason"]));
      // Something else was refunded: show what is left now, in this window too.
      if (error instanceof ApiError && [404, 409, 422].includes(error.status))
        forgetAll(queryClient);
    } finally {
      onSending(false);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <FormField
        label={`Amount in ${payment.currency}`}
        hint={`At most ${formatPrice(left, payment.currency)}.`}
        error={errors.amount?.message}
      >
        <Input inputMode="decimal" autoComplete="off" {...form.register("amount")} />
      </FormField>
      <FormField label="Reason" hint="Only admins can read it." error={errors.reason?.message}>
        <Textarea rows={3} {...form.register("reason")} />
      </FormField>
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
        <Button type="button" variant="ghost" disabled={isSubmitting} onClick={onDone}>
          Not now
        </Button>
        <Button type="submit" loading={isSubmitting}>
          Send refund
        </Button>
      </div>
    </form>
  );
}
