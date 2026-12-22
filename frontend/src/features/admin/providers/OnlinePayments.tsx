import { useMutation } from "@tanstack/react-query";
import { useId } from "react";

import { Alert } from "@/components/ui/alert";
import { Switch } from "@/components/ui/switch";

import { type AdminProvider, setOnlinePayments } from "../api";

/** Whether travelers pay this provider's new bookings on the website. */
export function OnlinePayments({
  provider,
  keep,
}: {
  provider: AdminProvider;
  keep: (changed: AdminProvider) => void;
}) {
  const id = useId();
  const change = useMutation({
    mutationFn: (enabled: boolean) => setOnlinePayments(provider.id, enabled),
    onSuccess: keep,
  });
  return (
    <div className="grid gap-4">
      <div className="flex items-start gap-3">
        <Switch
          id={id}
          aria-describedby={`${id}-hint`}
          checked={change.isPending ? change.variables : provider.online_payments}
          disabled={change.isPending}
          onChange={(event) => change.mutate(event.target.checked)}
        />
        <div className="text-sm">
          <label htmlFor={id} className="font-medium">
            Travelers pay new bookings online
          </label>
          <p id={`${id}-hint`} className="mt-0.5 max-w-prose text-muted-foreground">
            After the provider accepts, the traveler has to pay to confirm the booking. Bookings
            that exist already stay as they are. It only counts while the platform takes payments.
          </p>
        </div>
      </div>
      {change.isError ? (
        <Alert tone="danger">The change wasn&apos;t saved. Please try again.</Alert>
      ) : null}
    </div>
  );
}
