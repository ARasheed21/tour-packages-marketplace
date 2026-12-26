import { useInfiniteQuery } from "@tanstack/react-query";

import { FilterTabs } from "@/components/ui/filter-tabs";
import { Cell, type Columns, ListPanel, ListRow } from "@/components/ui/list-panel";
import { formatDate } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AdminUser, usersQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, SearchBox, SelectFilter } from "../components/Filters";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";
import { ROLE_LABEL, ROLES, USER_STATUSES } from "./status";
import { UserStatusBadge } from "./UserStatusBadge";

const USER_COLUMNS: Columns = {
  grid: "@4xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1.6fr)_minmax(0,1.5fr)_minmax(0,1.2fr)_minmax(0,0.8fr)_1rem]",
  heads: ["Name", "Email", "Kind of account", "Joined", "State"],
};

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
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter users"
          links={[null, ...ROLES].map((role) => ({
            to: pathWith({ role }),
            text: role ? `${ROLE_LABEL[role]}s` : "All",
            current: role === filter.role,
          }))}
        />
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
        <AdminList
          columns={USER_COLUMNS}
          query={useInfiniteQuery(usersQuery(filter))}
          what={["user", "users"]}
          narrowed={Boolean(filter.role ?? filter.status ?? filter.q)}
          all={listPath("users")}
          none="People show up here once they register."
        >
          {(user) => <UserRow user={user} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

function UserRow({ user }: { user: AdminUser }) {
  return (
    <ListRow
      columns={USER_COLUMNS}
      to={onePath("users", user.id)}
      title={user.name}
      end={<UserStatusBadge status={user.status} />}
    >
      <Cell>{user.email}</Cell>
      <Cell tone="muted">
        {ROLE_LABEL[user.role]}
        {user.provider ? ` (${user.provider.business_name})` : ""}
      </Cell>
      <Cell tone="muted">
        <span className="@4xl:sr-only">Joined </span>
        {formatDate(user.created_at)}
      </Cell>
    </ListRow>
  );
}
