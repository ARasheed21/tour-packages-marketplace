import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, EyeOff, Plus, Tags } from "lucide-react";
import { type ComponentProps, type ReactNode, useRef, useState } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge, type BadgeLook } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { countryName } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type Category, forgetAll } from "../api";
import { EntryForm } from "./EntryForm";
import { CATEGORIES, DESTINATIONS, type Entry, type Kind } from "./kinds";

const STATUS: Record<Category["status"], { text: string; look: BadgeLook }> = {
  active: { text: "In use", look: { Icon: CheckCircle2, tone: "success" } },
  inactive: { text: "Not in use", look: { Icon: EyeOff, tone: "neutral" } },
};

export function CategoriesPage() {
  return <CatalogPage kind={CATEGORIES} />;
}

export function DestinationsPage() {
  return <CatalogPage kind={DESTINATIONS} />;
}

function CatalogPage({ kind }: { kind: Kind }) {
  useDocumentTitle(kind.title);
  const query = useQuery(kind.query);
  const entries = query.data;
  return (
    <DashboardShell title={kind.title} description={kind.description}>
      <div className="mb-6">
        <EntryDialog kind={kind} entry={null} title={`Add a ${kind.one}`}>
          <Plus aria-hidden />
          Add a {kind.one}
        </EntryDialog>
      </div>
      {entries ? (
        entries.length ? (
          <ul className="grid gap-4 md:grid-cols-2">
            {entries.map((entry) => (
              <li key={entry.id}>
                <EntryCard kind={kind} entry={entry} />
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState icon={<Tags aria-hidden />} title={`No ${kind.many} yet`}>
            Providers need at least one before they can send a tour for review.
          </EmptyState>
        )
      ) : query.isError ? (
        <LoadError
          title={`The ${kind.many} didn't load`}
          error={query.error}
          retrying={query.isFetching}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <div role="status" className="grid gap-4 md:grid-cols-2">
          <span className="sr-only">Loading the {kind.many}</span>
          <Skeleton className="h-36 rounded-card" />
          <Skeleton className="h-36 rounded-card" />
        </div>
      )}
    </DashboardShell>
  );
}

function EntryCard({ kind, entry }: { kind: Kind; entry: Entry }) {
  const queryClient = useQueryClient();
  // Two countries can have a place with the same name.
  const name = entry.country_code
    ? `${entry.name}, ${countryName(entry.country_code)}`
    : entry.name;
  const used = entry.status === "active";
  const { text, look } = STATUS[entry.status];
  return (
    <article className="flex h-full flex-col rounded-card border border-border bg-surface p-4 shadow-card sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
            {entry.name}
          </h2>
          {entry.country_code ? (
            <p className="text-sm text-muted-foreground">{countryName(entry.country_code)}</p>
          ) : null}
        </div>
        <Badge look={look}>{text}</Badge>
      </div>
      {entry.description ? (
        <p className="mt-2 line-clamp-3 text-sm wrap-anywhere">{entry.description}</p>
      ) : null}
      <div className="mt-auto flex flex-wrap gap-3 pt-4">
        <EntryDialog
          kind={kind}
          entry={entry}
          title={`Edit ${name}`}
          button={{ variant: "outline", size: "sm", "aria-label": `Edit ${name}` }}
        >
          Edit
        </EntryDialog>
        <ActionDialog
          label={used ? "Stop using" : "Use again"}
          confirmLabel={used ? "Stop using it" : "Use it again"}
          button={{
            size: "sm",
            variant: "ghost",
            "aria-label": used ? `Stop using ${name}` : `Use ${name} again`,
          }}
          title={used ? `Stop using ${name}?` : `Use ${name} again?`}
          description={
            used
              ? "Providers can't choose it any more, and travelers can't filter by it. Live tours keep it. A tour that is offline or not sent yet needs another one before it can go to review."
              : "Providers can choose it again, and travelers can filter by it."
          }
          run={async () => {
            await kind.save(entry.id, { status: used ? "inactive" : "active" });
            forgetAll(queryClient);
          }}
        />
      </div>
    </article>
  );
}

/** A button, and the form it opens. */
function EntryDialog({
  kind,
  entry,
  title,
  button,
  children,
}: {
  kind: Kind;
  entry: Entry | null;
  title: string;
  button?: ComponentProps<typeof Button>;
  children: ReactNode;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  // Closing the window would not stop an answer that is on its way.
  const [sending, setSending] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <Button type="button" {...button} ref={trigger} onClick={() => setOpen(true)}>
        {children}
      </Button>
      <Modal
        open={open}
        onOpenChange={(next) => {
          if (!sending) setOpen(next);
        }}
        onClosed={() => trigger.current?.focus()}
        title={title}
        description={
          entry
            ? "The change shows on every tour that has it."
            : `Providers can choose the new ${kind.one} at once.`
        }
      >
        <EntryForm
          kind={kind}
          entry={entry}
          onSending={setSending}
          onSaved={() => {
            forgetAll(queryClient);
            setOpen(false);
          }}
        />
      </Modal>
    </>
  );
}
