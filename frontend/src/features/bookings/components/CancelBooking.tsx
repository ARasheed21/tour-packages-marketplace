import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { applyApiError } from "@/lib/form-errors";
import { formatDate } from "@/lib/format";

import { type Booking, cancelBooking, keepBooking } from "../api";
import { cancelSchema } from "../schemas";

type Input = z.input<typeof cancelSchema>;
type Output = z.output<typeof cancelSchema>;

/**
 * The button and its question. The page keeps this on screen when the booking changes meanwhile,
 * so an answer from the provider is explained in the open window instead of closing it.
 */
export function CancelBooking({
  booking,
  offered,
  onClosed,
}: {
  booking: Booking;
  /** Whether cancelling is possible now. Without it only an open window stays. */
  offered: boolean;
  /** Takes the keyboard focus when the booking changed, so the button is gone or going. */
  onClosed: () => void;
}) {
  const [open, setOpen] = useState(false);
  // Closing the window would not stop a cancellation that is on its way.
  const [sending, setSending] = useState(false);
  const button = useRef<HTMLButtonElement>(null);
  const changed = useRef(false);
  return (
    <>
      {offered ? (
        <Button ref={button} variant="outline" onClick={() => setOpen(true)}>
          Cancel booking
        </Button>
      ) : null}
      <Modal
        open={open}
        onOpenChange={(next) => {
          if (!sending) setOpen(next);
        }}
        onClosed={() => {
          if (changed.current || !button.current) onClosed();
          else button.current.focus();
        }}
        title="Cancel this booking?"
        description={`${booking.tour.title}, ${formatDate(booking.date)}. Your places are released, and this can't be undone.`}
      >
        <CancelForm
          booking={booking}
          onSending={setSending}
          onChanged={() => {
            changed.current = true;
          }}
          onDone={() => setOpen(false)}
        />
      </Modal>
    </>
  );
}

function CancelForm({
  booking,
  onSending,
  onChanged,
  onDone,
}: {
  booking: Booking;
  onSending: (sending: boolean) => void;
  onChanged: () => void;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  // The API refused because the booking moved on, so asking again makes no sense.
  const [refused, setRefused] = useState(false);
  const form = useForm<Input, unknown, Output>({
    resolver: zodResolver(cancelSchema),
    defaultValues: { reason: "" },
  });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ reason }) => {
    setProblem(null);
    onSending(true);
    try {
      keepBooking(queryClient, await cancelBooking(booking.id, reason));
      onChanged();
      onDone();
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["reason"]));
      if (error instanceof ApiError && error.status === 409) {
        setRefused(true);
        onChanged();
        void queryClient.invalidateQueries({ queryKey: ["bookings"] });
      }
    } finally {
      onSending(false);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      {refused ? null : (
        <FormField
          label="Reason"
          optional
          hint="The provider can read it."
          error={errors.reason?.message}
        >
          <Textarea rows={3} {...form.register("reason")} />
        </FormField>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
        <Button type="button" variant="ghost" disabled={isSubmitting} onClick={onDone}>
          {refused ? "Back to the booking" : "Keep booking"}
        </Button>
        {refused ? null : (
          <Button type="submit" variant="danger" loading={isSubmitting}>
            Cancel booking
          </Button>
        )}
      </div>
    </form>
  );
}
