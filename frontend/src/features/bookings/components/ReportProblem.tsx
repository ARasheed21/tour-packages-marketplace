import { useQueryClient } from "@tanstack/react-query";
import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";

import { type Booking, keepBooking, reportProblem } from "../api";

const NOTE_MAX = 1000;

const problemNote = z
  .string()
  .trim()
  .min(1, "Tell us what went wrong.")
  .max(NOTE_MAX, `Use at most ${NOTE_MAX} characters.`);

/** Stops the booking from completing by itself, so our team can look at it first. */
export function ReportProblem({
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
      label="Report a problem"
      button={{ variant: "outline" }}
      confirmLabel="Send to our team"
      title="Report a problem"
      description="Our team reads this and decides what happens with the booking. The provider is told that you reported a problem, but not what you wrote."
      field={{
        name: "note",
        label: "What went wrong?",
        hint: "For example: nobody was at the meeting point, or the tour was cut short.",
        schema: problemNote,
        input: <Textarea rows={4} />,
      }}
      offered={offered}
      run={async (note) => keepBooking(queryClient, await reportProblem(booking.id, note))}
      onRefused={() => void queryClient.invalidateQueries({ queryKey: ["bookings"] })}
      onClosed={onClosed}
    />
  );
}
