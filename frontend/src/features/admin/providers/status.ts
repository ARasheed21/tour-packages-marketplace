import type { ApprovalStatus } from "../api";

export const APPROVAL_STATUSES: readonly ApprovalStatus[] = [
  "pending",
  "approved",
  "rejected",
  "suspended",
];

export const APPROVAL_LABEL: Record<ApprovalStatus, string> = {
  pending: "Waiting for approval",
  approved: "Approved",
  rejected: "Turned down",
  suspended: "Suspended",
};

export function approvalText(status: ApprovalStatus): string {
  switch (status) {
    case "pending":
      return "Check the business below, then approve it or turn it down. Until then it can't create tours.";
    case "approved":
      return "This provider can create tours, send them for review and take bookings.";
    case "rejected":
      return "The provider can change the business profile and apply again. It then shows up here as waiting.";
    case "suspended":
      return "Travelers can't see this provider's tours, and the provider can't change anything.";
  }
}
