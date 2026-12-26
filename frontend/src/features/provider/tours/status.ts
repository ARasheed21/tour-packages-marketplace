import { formatPrice } from "@/lib/format";

import type { OwnTour, TourStatus } from "../api";

export const TOUR_STATUSES: readonly TourStatus[] = [
  "draft",
  "pending_review",
  "published",
  "rejected",
  "unpublished",
  "hidden",
  "archived",
];

export const TOUR_STATUS_LABEL: Record<TourStatus, string> = {
  draft: "Draft",
  pending_review: "In review",
  published: "Live",
  rejected: "Needs changes",
  unpublished: "Offline",
  hidden: "Hidden by our team",
  archived: "Archived",
};

export function readTourStatus(value: string | null): TourStatus | null {
  return TOUR_STATUSES.find((status) => status === value) ?? null;
}

/** The API locks the text and photos of all other tours. A live one can still change its price. */
export function isEditable(tour: Pick<OwnTour, "status">): boolean {
  return ["draft", "rejected", "unpublished"].includes(tour.status);
}

/** For what can also change while the tour is live, without a new approval: policy and features. */
export function takesLiveChanges(tour: Pick<OwnTour, "status">): boolean {
  return isEditable(tour) || tour.status === "published";
}

/** Dates can still change while a tour is live or in review. */
export function datesLocked(tour: Pick<OwnTour, "status">): boolean {
  return tour.status === "hidden" || tour.status === "archived";
}

/** What the status means, and what comes next. */
export function tourStatusText(status: TourStatus): string {
  switch (status) {
    case "draft":
      return "Only you can see this draft. Complete the list, then send it for review.";
    case "pending_review":
      return "Our team is checking this tour, so it can't be changed now. You can already add dates.";
    case "published":
      return "Travelers can find and book this tour. To change its text or photos, take it offline first. Its price, dates and cancellation policy can change at any time.";
    case "rejected":
      return "Our team asked for changes. Make them, then send the tour for review again.";
    case "unpublished":
      return "Travelers can't see this tour. Send it for review to bring it back.";
    case "hidden":
      return "Our team has hidden this tour, so it can't be changed. Contact us to resolve it.";
    case "archived":
      return "This tour is closed for good. You can still look at it.";
  }
}

type Listed = Pick<OwnTour, "status" | "price_per_person" | "from_price" | "currency">;

/** What travelers see in lists, when a date of a live tour costs something else. */
export function listedAt({ status, price_per_person, from_price, currency }: Listed): string {
  if (status !== "published" || !from_price || Number(from_price) === Number(price_per_person))
    return "";
  return `, listed at ${formatPrice(from_price, currency)}`;
}
