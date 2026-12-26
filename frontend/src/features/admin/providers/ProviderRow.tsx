import { Cell, type Columns, ListRow } from "@/components/ui/list-panel";
import { formatDate } from "@/lib/format";

import type { AdminProvider } from "../api";
import { onePath } from "../paths";
import { UserStatusBadge } from "../users/UserStatusBadge";
import { ApprovalBadge } from "./ApprovalBadge";

export function ProviderRow({
  provider,
  heading,
  columns,
}: {
  provider: AdminProvider;
  heading?: "h2" | "h3";
  columns?: Columns;
}) {
  return (
    <ListRow
      columns={columns}
      heading={heading}
      to={onePath("providers", provider.id)}
      title={provider.business_name}
      end={
        <>
          <ApprovalBadge status={provider.approval_status} />
          {provider.user.status === "suspended" ? <UserStatusBadge status="suspended" /> : null}
        </>
      }
    >
      <Cell>
        {provider.user.name}, {provider.user.email}
      </Cell>
      <Cell tone="muted">{provider.location}</Cell>
      <Cell tone="muted">
        <span className="@4xl:sr-only">Joined </span>
        {formatDate(provider.created_at)}
      </Cell>
    </ListRow>
  );
}
