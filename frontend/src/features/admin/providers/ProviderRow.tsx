import { formatDate } from "@/lib/format";

import type { AdminProvider } from "../api";
import { RowCard } from "../components/RowCard";
import { onePath } from "../paths";
import { UserStatusBadge } from "../users/UserStatusBadge";
import { ApprovalBadge } from "./ApprovalBadge";

export function ProviderRow({
  provider,
  heading,
}: {
  provider: AdminProvider;
  heading?: "h2" | "h3";
}) {
  return (
    <RowCard
      heading={heading}
      to={onePath("providers", provider.id)}
      title={provider.business_name}
      badge={
        <>
          <ApprovalBadge status={provider.approval_status} />
          {provider.user.status === "suspended" ? <UserStatusBadge status="suspended" /> : null}
        </>
      }
    >
      <p className="wrap-anywhere">
        {provider.user.name}, {provider.user.email}
      </p>
      <p className="wrap-anywhere text-muted-foreground">
        {provider.location ? `${provider.location}. ` : ""}Joined {formatDate(provider.created_at)}
      </p>
    </RowCard>
  );
}
