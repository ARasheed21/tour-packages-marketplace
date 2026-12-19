import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge } from "@/components/ui/badge";
import { formatMoment } from "@/lib/format";

import { deliveriesQuery, type Delivery, forgetAll, retryNotification } from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, SelectFilter } from "../components/Filters";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { DeliveryDrawer } from "./DeliveryDrawer";
import {
  CHANNEL_LABEL,
  CHANNELS,
  skipText,
  STATUS_LABEL,
  STATUS_LOOK,
  STATUSES,
  typeLabel,
  TYPES,
} from "./labels";

/** Every delivery of every notification: one row for the site, one for the email. */
export function Deliveries() {
  const queryClient = useQueryClient();
  const { oneOf } = useFilters();
  const filter = {
    status: oneOf("status", STATUSES),
    channel: oneOf("channel", CHANNELS),
    type: oneOf("type", TYPES),
  };
  const count = useRef<HTMLParagraphElement>(null);
  const [opened, setOpened] = useState<string | null>(null);
  // Only once the window is closed: the delivery may leave this list, and the window with it.
  const onClosed = () => {
    forgetAll(queryClient);
    count.current?.focus();
  };
  return (
    <>
      <FilterBar>
        <SelectFilter
          name="status"
          label="Status"
          value={filter.status}
          options={STATUSES.map((status) => [status, STATUS_LABEL[status]])}
        />
        <SelectFilter
          name="channel"
          label="Channel"
          value={filter.channel}
          options={CHANNELS.map((channel) => [channel, CHANNEL_LABEL[channel]])}
        />
        <SelectFilter
          name="type"
          label="About"
          value={filter.type}
          options={TYPES.map((type) => [type, typeLabel(type)])}
        />
      </FilterBar>
      <AdminList
        ref={count}
        query={useInfiniteQuery(deliveriesQuery(filter))}
        what={["delivery", "deliveries"]}
        narrowed={Object.values(filter).some(Boolean)}
        all={listPath("notifications")}
        none="Every notification that goes out is listed here."
      >
        {(delivery) => (
          <DeliveryRow
            delivery={delivery}
            onOpen={() => setOpened(delivery.notification_id)}
            onClosed={onClosed}
          />
        )}
      </AdminList>
      <DeliveryDrawer
        id={opened}
        onClose={() => setOpened(null)}
        onLost={() => count.current?.focus()}
      />
    </>
  );
}

/** Only failed emails can be sent again, and only while we still have the address. */
function canRetry({ channel, status, address_masked }: Delivery): boolean {
  return (
    channel === "email" && (status === "failed" || status === "dead") && address_masked !== null
  );
}

function DeliveryRow({
  delivery,
  onOpen,
  onClosed,
}: {
  delivery: Delivery;
  onOpen: () => void;
  onClosed: () => void;
}) {
  const { status, channel, address_masked, attempts } = delivery;
  const title = typeLabel(delivery.type);
  return (
    <article className="relative flex flex-wrap items-center justify-between gap-x-4 gap-y-3 rounded-card border border-border bg-surface p-4 text-sm shadow-card transition-shadow hover:shadow-raised sm:px-5">
      <div className="min-w-0">
        <h2 className="text-base font-semibold wrap-anywhere">
          <button
            type="button"
            onClick={onOpen}
            className="cursor-pointer text-left after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
          >
            {title}
          </button>
        </h2>
        <p className="wrap-anywhere text-muted-foreground">
          {CHANNEL_LABEL[channel]}
          {address_masked ? ` to ${address_masked}` : ""}, {formatMoment(delivery.created_at)}
        </p>
        {delivery.skip_reason ? <p className="mt-1">{skipText(delivery.skip_reason)}</p> : null}
        {delivery.last_error_code ? (
          <p className="mt-1 wrap-anywhere">
            {attempts === 1 ? "1 attempt" : `${attempts} attempts`}, last error:{" "}
            {delivery.last_error_code}
          </p>
        ) : null}
        {delivery.next_attempt_at ? (
          <p className="mt-1">Next attempt: {formatMoment(delivery.next_attempt_at)}</p>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Badge look={STATUS_LOOK[status]}>{STATUS_LABEL[status]}</Badge>
        <ActionDialog
          label="Retry"
          confirmLabel="Send again"
          button={{ size: "sm", className: "relative", "aria-label": `Retry: ${title}` }}
          offered={canRetry(delivery)}
          title="Send this email again?"
          description="It goes back into the queue with all its attempts, and leaves within seconds. If the cause isn't fixed, it fails again."
          run={() => retryNotification(delivery.notification_id)}
          onClosed={onClosed}
        />
      </div>
    </article>
  );
}
