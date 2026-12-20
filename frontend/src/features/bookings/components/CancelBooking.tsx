import { useQueryClient } from "@tanstack/react-query";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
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
  return (
    <ActionDialog
      label="Cancel booking"
      danger
      title="Cancel this booking?"
      description={`${booking.tour.title}, ${formatTourStart(booking.starts_at, booking.time_zone)}. Your places are released, and this can't be undone.`}
      keepLabel="Keep booking"
      backLabel="Back to the booking"
      field={{
        name: "reason",
        label: "Reason",
        optional: true,
        hint: "The provider can read it.",
        schema: cancelReason,
        input: <Textarea rows={3} />,
      }}
      offered={offered}
      run={async (reason) => keepBooking(queryClient, await cancelBooking(booking.id, reason))}
      onRefused={() => void queryClient.invalidateQueries({ queryKey: ["bookings"] })}
      onClosed={onClosed}
    />
  );
}
