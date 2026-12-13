import type { TourStatus } from "@/features/provider/api";

/** The order in which an admin meets them. */
export const ADMIN_TOUR_STATUSES: readonly TourStatus[] = [
  "pending_review",
  "published",
  "unpublished",
  "rejected",
  "hidden",
  "draft",
  "archived",
];

export const ADMIN_TOUR_LABEL: Record<TourStatus, string> = {
  pending_review: "To review",
  published: "Live",
  unpublished: "Offline",
  rejected: "Changes asked",
  hidden: "Hidden",
  draft: "Draft",
  archived: "Archived",
};

export function adminTourText(status: TourStatus): string {
  switch (status) {
    case "pending_review":
      return "Read the tour as a traveler would, then approve it or ask for changes.";
    case "published":
      return "Travelers can find and book this tour.";
    case "unpublished":
      return "Travelers can't see this tour. It comes back for review before it goes live again.";
    case "rejected":
      return "The provider was asked for changes. The tour comes back here once it is sent again.";
    case "hidden":
      return "An admin has hidden this tour. The provider can't change it or bring it back.";
    case "draft":
      return "The provider is still writing this tour, and has not sent it for review yet.";
    case "archived":
      return "This tour is closed for good.";
  }
}
