import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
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

import { type Booking, bookingQuery, cancelBooking, keepBooking } from "../api";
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
  onClosed: () => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      {offered ? (
        <Button variant="outline" onClick={() => setOpen(true)}>
          Cancel booking
        </Button>
      ) : null}
      <Modal
        open={open}
        onOpenChange={setOpen}
        onClosed={onClosed}
        title="Cancel this booking?"
        description={`${booking.tour.title}, ${formatDate(booking.date)}. Your places are released, and this can't be undone.`}
      >
        <CancelForm booking={booking} onDone={() => setOpen(false)} />
      </Modal>
    </>
  );
}

function CancelForm({ booking, onDone }: { booking: Booking; onDone: () => void }) {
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
    try {
      keepBooking(queryClient, await cancelBooking(booking.id, reason));
      onDone();
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["reason"]));
      if (error instanceof ApiError && error.status === 409) {
        setRefused(true);
        void queryClient.invalidateQueries({ queryKey: bookingQuery(booking.id).queryKey });
      }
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
        <Button type="button" variant="ghost" onClick={onDone}>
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
