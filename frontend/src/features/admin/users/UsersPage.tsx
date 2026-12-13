import { useInfiniteQuery } from "@tanstack/react-query";

import { FilterLinks } from "@/components/ui/filter-links";
import { formatDate } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AdminUser, usersQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, SearchBox, SelectFilter } from "../components/Filters";
import { RowCard } from "../components/RowCard";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";
import { ROLE_LABEL, ROLES, USER_STATUSES } from "./status";
import { UserStatusBadge } from "./UserStatusBadge";

export function UsersPage() {
  useDocumentTitle("Users");
  const { pathWith, oneOf, text } = useFilters();
  const filter = {
    role: oneOf("role", ROLES),
    status: oneOf("status", USER_STATUSES),
    q: text("q"),
  };
  return (
    <DashboardShell title="Users" description="Every account, newest first.">
      <FilterBar>
        <SearchBox label="Search users" placeholder="Name or email" />
        <SelectFilter
          name="status"
          label="State"
          value={filter.status}
          options={[
            ["active", "Active"],
            ["suspended", "Suspended"],
          ]}
        />
      </FilterBar>
      <FilterLinks
        label="Filter users"
        links={[null, ...ROLES].map((role) => ({
          to: pathWith({ role }),
          text: role ? `${ROLE_LABEL[role]}s` : "All",
          current: role === filter.role,
        }))}
      />
      <AdminList
        query={useInfiniteQuery(usersQuery(filter))}
        what={["user", "users"]}
        narrowed={Boolean(filter.role ?? filter.status ?? filter.q)}
        all={listPath("users")}
        none="People show up here once they register."
      >
        {(user) => <UserRow user={user} />}
      </AdminList>
    </DashboardShell>
  );
}

function UserRow({ user }: { user: AdminUser }) {
  return (
    <RowCard
      to={onePath("users", user.id)}
      title={user.name}
      badge={<UserStatusBadge status={user.status} />}
    >
      <p className="wrap-anywhere">{user.email}</p>
      <p className="wrap-anywhere text-muted-foreground">
        {ROLE_LABEL[user.role]}
        {user.provider ? ` (${user.provider.business_name})` : ""}. Joined{" "}
        {formatDate(user.created_at)}
      </p>
    </RowCard>
  );
}
