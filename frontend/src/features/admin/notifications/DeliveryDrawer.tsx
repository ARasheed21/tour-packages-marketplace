import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useRef } from "react";

import { Badge } from "@/components/ui/badge";
import { LoadOne } from "@/components/ui/load-one";
import { formatMoment } from "@/lib/format";

import { type AdminNotification, type Delivery, notificationQuery } from "../api";
import { TextLink } from "../components/OnePage";
import { onePath } from "../paths";
import {
  CHANNEL_LABEL,
  OUTCOME_LABEL,
  skipText,
  STATUS_LABEL,
  STATUS_LOOK,
  typeLabel,
} from "./labels";

/** One notification from the side: what the person reads, and every attempt to deliver it. */
export function DeliveryDrawer({
  id,
  onClose,
  onLost,
}: {
  /** The notification, or null while the drawer is closed. */
  id: string | null;
  onClose: () => void;
  /** Takes the keyboard focus when the row that opened the drawer is gone. */
  onLost: () => void;
}) {
  const opener = useRef<Element | null>(null);
  return (
    <Dialog.Root
      open={id !== null}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[rgb(0_20_40/0.55)] backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          onOpenAutoFocus={() => {
            opener.current = document.activeElement;
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            if (opener.current instanceof HTMLElement && opener.current.isConnected)
              opener.current.focus();
            else onLost();
          }}
          className="fixed inset-y-0 right-0 z-50 w-[min(32rem,100vw)] overflow-y-auto bg-surface p-5 shadow-overlay focus:outline-none sm:p-6"
        >
          <Dialog.Close
            aria-label="Close"
            className="absolute top-4 right-4 grid size-10 place-items-center rounded-full text-primary hover:bg-primary-soft focus-visible:outline-2"
          >
            <X className="size-5" aria-hidden />
          </Dialog.Close>
          {id === null ? null : <Content id={id} />}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function Content({ id }: { id: string }) {
  const query = useQuery(notificationQuery(id));
  return (
    <>
      <Dialog.Title className="pr-12 text-lg font-semibold wrap-anywhere">
        {query.data?.title ?? "Notification"}
      </Dialog.Title>
      <div className="mt-2">
        <LoadOne
          query={query}
          what="notification"
          gone={<p className="text-sm">This notification is gone. Old ones are removed.</p>}
        >
          {(notification) => <Details notification={notification} />}
        </LoadOne>
      </div>
    </>
  );
}

function Details({ notification }: { notification: AdminNotification }) {
  const { body, created_at, read_at, in_app, recipient_id, deliveries, attempts } = notification;
  return (
    <div className="grid gap-5 text-sm">
      <div>
        <p className="wrap-anywhere whitespace-pre-line">{body}</p>
        <p className="mt-2 text-muted-foreground">
          {typeLabel(notification.type)}, {formatMoment(created_at)}
          {in_app ? (read_at ? `, read ${formatMoment(read_at)}` : ", not read yet") : ""}
        </p>
        <p className="mt-2">
          <TextLink to={onePath("users", recipient_id)}>Open the account</TextLink>
        </p>
      </div>
      {deliveries.map((delivery) => (
        <DeliveryPart
          key={delivery.id}
          delivery={delivery}
          attempts={attempts.filter(({ delivery_id }) => delivery_id === delivery.id)}
        />
      ))}
    </div>
  );
}

function DeliveryPart({
  delivery: { channel, status, address_masked, skip_reason, next_attempt_at },
  attempts,
}: {
  delivery: Delivery;
  attempts: AdminNotification["attempts"];
}) {
  return (
    <section className="rounded-card border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold">{CHANNEL_LABEL[channel]}</h3>
        <Badge look={STATUS_LOOK[status]}>{STATUS_LABEL[status]}</Badge>
      </div>
      {address_masked ? <p className="mt-1 wrap-anywhere">To {address_masked}</p> : null}
      {skip_reason ? <p className="mt-1">{skipText(skip_reason)}</p> : null}
      {next_attempt_at ? (
        <p className="mt-1">Next attempt: {formatMoment(next_attempt_at)}</p>
      ) : null}
      {attempts.length ? (
        <ol className="mt-3 grid gap-2 border-t border-border pt-3">
          {attempts.map(({ attempt, provider, outcome, error_code, started_at }) => (
            <li key={`${started_at} ${provider}`} className="wrap-anywhere">
              <span className="font-medium">
                Attempt {attempt}, {provider}: {OUTCOME_LABEL[outcome]}
              </span>
              <span className="block text-xs text-muted-foreground">
                {formatMoment(started_at)}
                {error_code ? `, error ${error_code}` : ""}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  );
}
