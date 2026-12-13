import { useAuth } from "@/auth/AuthContext";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Textarea } from "@/components/ui/input";
import { Section } from "@/components/ui/section";
import { optionalText } from "@/features/auth/schemas";
import { Details } from "@/features/bookings/components/Details";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type AdminUser, keepOne, setUserStatus, userQuery } from "../api";
import { MailLink, OnePage, OneTitle, Related, StatusCard, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useDecision } from "../use-decision";
import { ROLE_LABEL } from "./status";
import { UserStatusBadge } from "./UserStatusBadge";

/** What else ends with the account. */
function consequence({ role, provider }: AdminUser): string {
  if (role === "admin") return "This person can't help run the marketplace any more.";
  if (role === "traveler")
    return "Requests still waiting for an answer are cancelled. We email their providers, up to 50 a day. Accepted bookings stay, so check them afterwards.";
  return provider?.approval_status === "approved"
    ? "The business is suspended too: its live tours go offline, and requests still waiting for an answer are closed. We email those travelers, up to 50 a day. Accepted bookings stay, so check them afterwards."
    : "This person gets no email about it.";
}

export function UserPage() {
  return (
    <OnePage query={userQuery} what="user" list={{ to: listPath("users"), label: "Users" }}>
      {(user) => <User user={user} />}
    </OnePage>
  );
}

function User({ user }: { user: AdminUser }) {
  useDocumentTitle(user.name);
  const { queryClient, status, dialog } = useDecision();
  const own = useAuth().user?.id === user.id;
  const active = user.status === "active";
  const change = async (target: AdminUser["status"], reason: string | null) =>
    keepOne(queryClient, "users", await setUserStatus(user.id, target, reason));
  const reason = {
    name: "reason",
    label: "Reason",
    optional: true,
    hint: "Kept in the audit log. This person doesn't see it.",
    schema: optionalText(1000),
    input: <Textarea rows={3} />,
  };
  return (
    <>
      <OneTitle title={user.name}>{ROLE_LABEL[user.role]}</OneTitle>
      <div className="grid gap-5">
        <StatusCard
          ref={status}
          badge={<UserStatusBadge status={user.status} />}
          text={
            own
              ? "This is your own account, so only another admin can suspend it."
              : active
                ? "This person can log in and use the marketplace."
                : "This person can't log in."
          }
          actions={
            <>
              <ActionDialog
                {...dialog}
                label="Suspend"
                confirmLabel="Suspend account"
                danger
                offered={active && !own}
                title="Suspend this account?"
                description={`${user.name} is logged out everywhere at once. ${consequence(user)}`}
                field={reason}
                run={(text) => change("suspended", text)}
              />
              <ActionDialog
                {...dialog}
                label="Reactivate"
                confirmLabel="Reactivate account"
                button={{ variant: "primary" }}
                offered={!active}
                title="Reactivate this account?"
                description={
                  user.provider?.approval_status === "suspended"
                    ? `${user.name} can log in again. The business stays suspended until you lift that on its own page.`
                    : `${user.name} can log in again.`
                }
                field={reason}
                run={(text) => change("active", text)}
              />
            </>
          }
        />

        <Section title="Details">
          <Details
            rows={[
              ["Email", <MailLink key="email" email={user.email} />],
              ["Phone", user.phone],
              [
                "Business",
                user.provider ? (
                  <TextLink key="business" to={onePath("providers", user.provider.id)}>
                    {user.provider.business_name}
                  </TextLink>
                ) : null,
              ],
              ["Joined", formatMoment(user.created_at)],
            ]}
          />
        </Section>

        <Related
          links={[
            ...(user.role === "traveler"
              ? ([
                  [listPath("bookings", { traveler: user.id }), "Bookings of this traveler"],
                ] as const)
              : []),
            [listPath("audit-log", { actor: user.id }), "What this person did"],
            [listPath("audit-log", { type: "user", entity: user.id }), "History of this account"],
          ]}
        />
      </div>
    </>
  );
}
