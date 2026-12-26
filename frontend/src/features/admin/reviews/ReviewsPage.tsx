import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, EyeOff } from "lucide-react";
import { useRef } from "react";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge, type BadgeLook } from "@/components/ui/badge";
import { FilterTabs } from "@/components/ui/filter-tabs";
import { ListPanel } from "@/components/ui/list-panel";
import { Stars } from "@/features/tours/components/Rating";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  type AdminReview,
  forgetAll,
  moderateReview,
  reviewsQuery,
  type ReviewStatus,
  tourQuery,
} from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, NarrowedTo, SelectFilter } from "../components/Filters";
import { TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";

const STATUSES: readonly ReviewStatus[] = ["visible", "hidden"];
const LABEL: Record<ReviewStatus, string> = { visible: "Visible", hidden: "Hidden" };
const LOOK: Record<ReviewStatus, BadgeLook> = {
  visible: { Icon: Eye, tone: "success" },
  hidden: { Icon: EyeOff, tone: "neutral" },
};
const RATINGS = ["1", "2", "3", "4", "5"] as const;

export function ReviewsPage() {
  useDocumentTitle("Reviews");
  const queryClient = useQueryClient();
  const { pathWith, oneOf, id } = useFilters();
  const rating = oneOf("rating", RATINGS);
  const filter = {
    status: oneOf("status", STATUSES),
    rating: rating && Number(rating),
    tour: id("tour"),
  };
  const count = useRef<HTMLParagraphElement>(null);
  // Only once the window is closed: the review may leave this list, and the window with it.
  const onClosed = () => {
    forgetAll(queryClient);
    count.current?.focus();
  };
  return (
    <DashboardShell
      title="Reviews"
      description="What travelers wrote after their trips, newest first."
    >
      {filter.tour ? <OfTour id={filter.tour} all={pathWith({ tour: null })} /> : null}
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter reviews"
          links={[null, ...STATUSES].map((status) => ({
            to: pathWith({ status }),
            text: status ? LABEL[status] : "All",
            current: status === filter.status,
          }))}
        />
        <FilterBar>
          <SelectFilter
            name="rating"
            label="Stars"
            value={rating}
            options={RATINGS.map((stars) => [stars, stars === "1" ? "1 star" : `${stars} stars`])}
          />
        </FilterBar>
        <AdminList
          ref={count}
          query={useInfiniteQuery(reviewsQuery(filter))}
          what={["review", "reviews"]}
          narrowed={Object.values(filter).some(Boolean)}
          all={listPath("reviews")}
          none="Travelers can review a tour once their booking is completed."
        >
          {(review) => <ReviewRow review={review} onClosed={onClosed} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

function OfTour({ id, all }: { id: string; all: string }) {
  const { data } = useQuery(tourQuery(id));
  return <NarrowedTo to={all}>{`Reviews of ${data?.title ?? "one tour"}`}</NarrowedTo>;
}

function ReviewRow({ review, onClosed }: { review: AdminReview; onClosed: () => void }) {
  const { id, tour, traveler, status } = review;
  return (
    <article className="px-4 py-4 sm:px-5">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0">
          <h2 className="text-[1.0625rem] leading-snug font-semibold">
            <TextLink to={onePath("tours", tour.id)}>{tour.title}</TextLink>
          </h2>
          <p className="mt-1 text-sm wrap-anywhere text-muted-foreground">
            By <TextLink to={onePath("users", traveler.id)}>{traveler.name}</TextLink>,{" "}
            {formatMoment(review.created_at)}
          </p>
        </div>
        <Badge look={LOOK[status]}>{LABEL[status]}</Badge>
      </div>
      <div className="mt-3">
        <Stars rating={review.rating} />
        {review.confirmed ? null : (
          <p className="mt-1.5 text-sm text-muted-foreground">
            Not a confirmed traveler, so the stars don&apos;t count for the tour.
          </p>
        )}
        {review.comment ? (
          <p className="mt-1.5 max-w-prose text-sm leading-relaxed wrap-anywhere whitespace-pre-line">
            {review.comment}
          </p>
        ) : (
          <p className="mt-1.5 text-sm text-muted-foreground">Only stars, no text.</p>
        )}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-3">
        <ActionDialog
          label="Hide"
          confirmLabel="Hide review"
          danger
          button={{ size: "sm", "aria-label": `Hide the review by ${traveler.name}` }}
          offered={status === "visible"}
          title="Hide this review?"
          description="Visitors can't read it any more, and its stars no longer count for the tour. You can restore it later."
          run={() => moderateReview(id, "hide")}
          onClosed={onClosed}
        />
        <ActionDialog
          label="Restore"
          confirmLabel="Restore review"
          button={{ size: "sm", "aria-label": `Restore the review by ${traveler.name}` }}
          offered={status === "hidden"}
          title="Restore this review?"
          description="Visitors can read it again, and its stars count for the tour."
          run={() => moderateReview(id, "restore")}
          onClosed={onClosed}
        />
        <p className="text-sm">
          <TextLink to={onePath("bookings", review.booking_id)}>Open the booking</TextLink>
        </p>
      </div>
    </article>
  );
}
