import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
import { type Penalty, penaltyText } from "@/features/cancellation/terms";
import { formatTourStart } from "@/lib/format";

import { type Booking, cancelBooking, keepBooking } from "../api";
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
          <p className="font-semibold">
            {penalty.penalty_percent > 0
              ? penaltyText(penalty, booking.currency, booking.payment_required)
              : booking.payment_required && booking.status === "accepted"
                ? "Cancelling is free now. Our team returns your payment to you."
                : "Cancelling is free now."}
          </p>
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
