import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
import { type Penalty, penaltyText } from "@/features/cancellation/terms";
import { formatTourStart } from "@/lib/format";

import { type Booking, cancelBooking, keepBooking, paymentQuery } from "../api";
import { refundIfCancelled } from "../payment";
import { cancelReason } from "../schemas";

export function CancelBooking({
  booking,
  offered,
  onClosed,
}: {
  booking: Booking;
  offered: boolean;
  onClosed: () => void;
}) {
  const queryClient = useQueryClient();
  const loaded = booking.cancellation_now;
  // The amount the API named when it refused. It counts until the booking is loaded again.
  const [newer, setNewer] = useState<{ than: typeof loaded; penalty: Penalty } | null>(null);
  const penalty = newer && newer.than === loaded ? newer.penalty : loaded;
  const paid = booking.payment_required && booking.status === "accepted";
  const { data: payment } = useQuery({ ...paymentQuery(booking.id), enabled: paid });
  const refund = penalty && refundIfCancelled(payment, penalty.penalty_amount);
  return (
    <ActionDialog
      label="Cancel booking"
      danger
      title="Cancel this booking?"
      description={`${booking.tour.title}, ${formatTourStart(booking.starts_at, booking.time_zone)}. Your places are released, and this can't be undone.`}
      keepLabel="Keep booking"
      backLabel="Back to the booking"
      notice={
        penalty ? (
          <div className="grid gap-1 font-semibold">
            <p>
              {penalty.penalty_percent > 0
                ? penaltyText(penalty, booking.currency, booking.payment_required)
                : paid && !refund
                  ? "Cancelling is free now, and your payment goes back to you."
                  : "Cancelling is free now."}
            </p>
            {refund ? <p>{refund}</p> : null}
          </div>
        ) : null
      }
      field={{
        name: "reason",
        label: "Reason",
        optional: true,
        hint: "The provider can read it.",
        schema: cancelReason,
        input: <Textarea rows={3} />,
      }}
      offered={offered}
      run={async (reason) =>
        keepBooking(queryClient, await cancelBooking(booking.id, reason, penalty?.penalty_amount))
      }
      onRetry={{
        CANCELLATION_PENALTY_CHANGED: (error) =>
          setNewer({ than: loaded, penalty: error.details as unknown as Penalty }),
      }}
      onRefused={() => void queryClient.invalidateQueries({ queryKey: ["bookings"] })}
      onClosed={onClosed}
    />
  );
}
