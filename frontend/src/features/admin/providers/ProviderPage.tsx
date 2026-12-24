import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
import { Quote, Section } from "@/components/ui/section";
import { Details } from "@/features/bookings/components/Details";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import {
  type AdminProvider,
  approveProvider,
  keepOne,
  providerQuery,
  rejectProvider,
  suspendProvider,
} from "../api";
import { MailLink, OnePage, OneTitle, Related, StatusCard, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useDecision } from "../use-decision";
import { UserStatusBadge } from "../users/UserStatusBadge";
import { ApprovalBadge } from "./ApprovalBadge";
import { OnlineEarnings } from "./OnlineEarnings";
import { OnlinePayments } from "./OnlinePayments";
import { approvalText } from "./status";

export function ProviderPage() {
  return (
    <OnePage
      query={providerQuery}
      what="provider"
      list={{ to: listPath("providers"), label: "Providers" }}
    >
      {(provider) => <Provider provider={provider} />}
    </OnePage>
  );
}

function Provider({ provider }: { provider: AdminProvider }) {
  useDocumentTitle(provider.business_name);
  const { queryClient, status, dialog } = useDecision();
  const { id, business_name: name, approval_status: approval, user } = provider;
  const keep = (changed: AdminProvider) => keepOne(queryClient, "providers", changed);
  // Nobody could run the business, so the API approves it only once the account is back.
  const blocked =
    user.status === "suspended" && (approval === "pending" || approval === "suspended");
  const reactivateFirst = {
    ACCOUNT_SUSPENDED: `Reactivate ${user.name}'s account first. It is suspended, so nobody could run this business.`,
  };
  return (
    <>
      <OneTitle title={name}>{provider.location}</OneTitle>
      <div className="grid gap-5">
        <StatusCard
          ref={status}
          badge={<ApprovalBadge status={approval} />}
          text={approvalText(approval)}
          actions={
            <>
              <ActionDialog
                {...dialog}
                label="Approve"
                confirmLabel="Approve provider"
                button={{ variant: "primary" }}
                offered={approval === "pending" && !blocked}
                title="Approve this provider?"
                description={`${name} can then create tours. Each tour still comes to you for review before travelers see it.`}
                explain={reactivateFirst}
                run={async () => keep(await approveProvider(id))}
              />
              <ActionDialog
                {...dialog}
                label="Turn down"
                confirmLabel="Turn down provider"
                danger
                offered={approval === "pending"}
                title="Turn down this provider?"
                description={`${name} can change the business profile and apply again.`}
                field={{
                  name: "reason",
                  label: "Reason",
                  hint: "The provider reads it.",
                  schema: z
                    .string()
                    .trim()
                    .min(1, "Write what is missing.")
                    .max(1000, "Use at most 1000 characters."),
                  input: <Textarea rows={3} />,
                }}
                run={async (reason) => keep(await rejectProvider(id, reason))}
              />
              <ActionDialog
                {...dialog}
                label="Suspend"
                confirmLabel="Suspend provider"
                danger
                offered={approval === "approved"}
                title="Suspend this provider?"
                description={`All live tours of ${name} go offline, and requests still waiting for an answer are closed. We email those travelers, up to 50 a day. Accepted bookings that wait for a payment are cancelled. The others stay, so check them afterwards.`}
                run={async () => keep(await suspendProvider(id))}
              />
              <ActionDialog
                {...dialog}
                label="Lift suspension"
                button={{ variant: "primary" }}
                offered={approval === "suspended" && !blocked}
                title="Lift this suspension?"
                description={`${name} can work again. The tours stay offline until the provider sends them for review and you approve them.`}
                explain={reactivateFirst}
                run={async () => keep(await approveProvider(id))}
              />
            </>
          }
        >
          {blocked ? (
            <p className="mt-4 max-w-prose text-sm">
              {user.name}&apos;s account is suspended, so reactivate that first.{" "}
              <TextLink to={onePath("users", user.id)}>Open the account</TextLink>
            </p>
          ) : null}
          {provider.rejection_reason ? (
            <Quote title="Reason the provider got">{provider.rejection_reason}</Quote>
          ) : null}
        </StatusCard>

        <Section title="Online payments">
          <OnlinePayments provider={provider} keep={keep} />
        </Section>

        <Section title="Online earnings">
          <OnlineEarnings providerId={id} />
        </Section>

        <Section title="Business">
          <Details
            rows={[
              ["About", provider.description ?? "Nothing written yet"],
              ["Location", provider.location],
              [
                "Contact email",
                provider.contact_email ? <MailLink email={provider.contact_email} /> : null,
              ],
              ["Phone", provider.phone],
              [
                "Logo",
                provider.logo_url ? (
                  <img
                    key="logo"
                    src={provider.logo_url}
                    alt={`Logo of ${provider.business_name}`}
                    loading="lazy"
                    className="size-14 rounded-button border border-border object-contain"
                  />
                ) : null,
              ],
              ["Joined", formatMoment(provider.created_at)],
            ]}
          />
        </Section>

        <Section title="Account">
          <Details
            rows={[
              [
                "Name",
                <TextLink key="name" to={onePath("users", user.id)}>
                  {user.name}
                </TextLink>,
              ],
              ["Email", <MailLink key="email" email={user.email} />],
              ["State", <UserStatusBadge key="state" status={user.status} />],
            ]}
          />
        </Section>

        <Related
          links={[
            [listPath("tours", { provider: id }), "Tours of this provider"],
            [listPath("bookings", { provider: id }), "Bookings of this provider"],
            [listPath("audit-log", { type: "provider", entity: id }), "History"],
          ]}
        />
      </div>
    </>
  );
}
