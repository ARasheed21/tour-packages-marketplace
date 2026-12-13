import type { Role, UserStatus } from "../api";

export const ROLES: readonly Role[] = ["traveler", "provider", "admin"];
export const ROLE_LABEL: Record<Role, string> = {
  traveler: "Traveler",
  provider: "Provider",
  admin: "Admin",
};
export const USER_STATUSES: readonly UserStatus[] = ["active", "suspended"];
export const USER_STATUS_LABEL: Record<UserStatus, string> = {
  active: "Active",
  suspended: "Account suspended",
};
