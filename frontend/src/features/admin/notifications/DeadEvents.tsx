import { useInfiniteQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { ListPanel } from "@/components/ui/list-panel";
import { formatMoment } from "@/lib/format";

import { type DeadEvent, deadEventsQuery, forgetAll, retryEvent } from "../api";
import { AdminList } from "../components/AdminList";
import { listPath } from "../paths";

/** What happened on the site, but could not be turned into notifications. */
export function DeadEvents() {
  const queryClient = useQueryClient();
  const count = useRef<HTMLParagraphElement>(null);
  const onClosed = () => {
    forgetAll(queryClient);
    count.current?.focus();
  };
  return (
    <ListPanel>
      <AdminList
        ref={count}
        query={useInfiniteQuery(deadEventsQuery)}
        what={["dead event", "dead events"]}
        narrowed={false}
        all={listPath("notifications", { tab: "events" })}
        none="When something happens but nobody could be told about it, it is listed here."
      >
        {(event) => <EventRow event={event} onClosed={onClosed} />}
      </AdminList>
    </ListPanel>
  );
}

function EventRow({ event, onClosed }: { event: DeadEvent; onClosed: () => void }) {
  const { id, type, attempts, last_error, created_at } = event;
  return (
    <article className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3 px-4 py-3.5 text-sm sm:px-5">
      <div className="min-w-0">
        <h2 className="text-base font-semibold wrap-anywhere">{type}</h2>
        <p className="text-muted-foreground">
          {formatMoment(created_at)}, {attempts === 1 ? "1 attempt" : `${attempts} attempts`}
        </p>
        {last_error ? <p className="mt-1 wrap-anywhere">{last_error}</p> : null}
      </div>
      <ActionDialog
        label="Retry"
        confirmLabel="Process again"
        button={{ size: "sm", "aria-label": `Retry: ${type}` }}
        title="Process this event again?"
        description="The people it is about are told now, even if it happened a while ago. If the cause isn't fixed, it comes back here."
        run={() => retryEvent(id)}
        onClosed={onClosed}
      />
    </article>
  );
}
