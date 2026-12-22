import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, EyeOff, Plus, Star } from "lucide-react";
import { type ComponentProps, type ReactNode, useRef, useState } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { LoadOne } from "@/components/ui/load-one";
import { Modal } from "@/components/ui/modal";
import { PenaltyTable } from "@/features/cancellation/CancellationTerms";
import type { CancellationPolicy } from "@/features/cancellation/terms";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { forgetAll, policiesQuery, updatePolicy } from "../api";
import { NewPolicyForm } from "./NewPolicyForm";
import { PolicyTextForm } from "./PolicyTextForm";

export function PoliciesPage() {
  useDocumentTitle("Cancellation policies");
  const query = useQuery(policiesQuery);
  return (
    <DashboardShell
      title="Cancellation policies"
      description="What a traveler loses by cancelling. Providers choose one of these for each tour."
    >
      <div className="mb-6">
        <FormDialog
          title="Add a cancellation policy"
          description="Providers can choose it at once."
          label={
            <>
              <Plus aria-hidden />
              Add a policy
            </>
          }
        >
          {(form) => <NewPolicyForm {...form} />}
        </FormDialog>
      </div>
      <LoadOne query={query} what="cancellation policies" gone={null}>
        {(policies) => (
          <ul className="grid gap-4 md:grid-cols-2">
            {policies.map((policy) => (
              <li key={policy.id}>
                <PolicyCard policy={policy} />
              </li>
            ))}
          </ul>
        )}
      </LoadOne>
    </DashboardShell>
  );
}

function PolicyCard({ policy }: { policy: CancellationPolicy }) {
  const queryClient = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  const { id, name, description, is_active: active, is_default: isDefault } = policy;
  const change = async (changes: Parameters<typeof updatePolicy>[1]) => {
    await updatePolicy(id, changes);
    forgetAll(queryClient);
  };
  const dialog = {
    onRefused: () => forgetAll(queryClient),
    // The button that was pressed can be gone.
    onClosed: () => heading.current?.focus(),
  };
  return (
    <article className="flex h-full flex-col rounded-card border border-border bg-surface p-4 shadow-card sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <h2
          ref={heading}
          tabIndex={-1}
          className="min-w-0 text-[1.0625rem] leading-snug font-semibold wrap-anywhere focus:outline-none"
        >
          {name}
        </h2>
        <div className="flex flex-wrap gap-2">
          {isDefault ? <Badge look={{ Icon: Star, tone: "info" }}>New tours get it</Badge> : null}
          {active ? (
            <Badge look={{ Icon: CheckCircle2, tone: "success" }}>In use</Badge>
          ) : (
            <Badge look={{ Icon: EyeOff, tone: "neutral" }}>Not in use</Badge>
          )}
        </div>
      </div>
      <p className="mt-2 mb-3 text-sm wrap-anywhere whitespace-pre-line">{description}</p>
      <PenaltyTable terms={policy} />
      <div className="mt-auto flex flex-wrap gap-3 pt-4">
        <FormDialog
          title={`Edit ${name}`}
          description="Only the words can change. Bookings that exist keep the words they were made with."
          label="Edit text"
          button={{ variant: "outline", size: "sm", "aria-label": `Edit text of ${name}` }}
        >
          {(form) => <PolicyTextForm policy={policy} {...form} />}
        </FormDialog>
        <ActionDialog
          label="Make default"
          offered={active && !isDefault}
          button={{ size: "sm", variant: "ghost", "aria-label": `Make default: ${name}` }}
          title={`Start new tours with ${name}?`}
          description="Tours that exist keep their policy, and providers can still choose another one."
          run={() => change({ is_default: true })}
          {...dialog}
        />
        <ActionDialog
          label={active ? "Stop using" : "Use again"}
          confirmLabel={active ? "Stop using it" : "Use it again"}
          offered={!isDefault}
          button={{
            size: "sm",
            variant: "ghost",
            "aria-label": active ? `Stop using ${name}` : `Use again: ${name}`,
          }}
          title={active ? `Stop using ${name}?` : `Use ${name} again?`}
          description={
            active
              ? "Providers can't choose it any more. Tours that have it keep it, and so do bookings."
              : "Providers can choose it again."
          }
          run={() => change({ is_active: !active })}
          explain={{
            CANCELLATION_POLICY_INACTIVE:
              "New tours start with this policy, so it has to stay in use. Make another one the default first.",
          }}
          {...dialog}
        />
      </div>
    </article>
  );
}

/** A button, and the form it opens. */
function FormDialog({
  title,
  description,
  label,
  button,
  children,
}: {
  title: string;
  description: string;
  label: ReactNode;
  button?: ComponentProps<typeof Button>;
  children: (form: { onSending: (sending: boolean) => void; onSaved: () => void }) => ReactNode;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  // Closing the window would not stop an answer that is on its way.
  const [sending, setSending] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <>
      <Button type="button" {...button} ref={trigger} onClick={() => setOpen(true)}>
        {label}
      </Button>
      <Modal
        open={open}
        onOpenChange={(next) => {
          if (!sending) setOpen(next);
        }}
        onClosed={() => trigger.current?.focus()}
        title={title}
        description={description}
      >
        {children({
          onSending: setSending,
          onSaved: () => {
            forgetAll(queryClient);
            setOpen(false);
          },
        })}
      </Modal>
    </>
  );
}
