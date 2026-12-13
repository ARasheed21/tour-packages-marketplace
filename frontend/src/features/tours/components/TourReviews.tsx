import { useInfiniteQuery } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { LoadError, Skeleton } from "@/components/ui/states";
import { formatMonth } from "@/lib/format";

import { type Review, tourReviewsQuery } from "../api";
import { Stars } from "./Rating";

export function TourReviews({ tourId }: { tourId: string }) {
  const query = useInfiniteQuery(tourReviewsQuery(tourId));
  const reviews = query.data?.pages.flatMap((page) => page.items) ?? [];

  if (query.isPending) {
    return (
      <div role="status" className="grid gap-3">
        <span className="sr-only">Loading reviews</span>
        <Skeleton className="h-4 w-32" />
        <Skeleton className="h-4 w-4/5" />
      </div>
    );
  }
  if (query.isError) {
    return (
      <>
        <ReviewList reviews={reviews} />
        <LoadError
          className="mt-4"
          title="The reviews didn't load"
          error={query.error}
          retrying={query.isFetching}
          onRetry={() =>
            void (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())
          }
        />
      </>
    );
  }
  if (reviews.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Travelers can review this tour once they have been on it.
      </p>
    );
  }
  return (
    <>
      <ReviewList reviews={reviews} />
      {query.hasNextPage ? (
        <Button
          variant="outline"
          size="sm"
          className="mt-5"
          loading={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          Show more reviews
        </Button>
      ) : null}
    </>
  );
}

function ReviewList({ reviews }: { reviews: Review[] }) {
  return (
    <ul className="divide-y divide-border">
      {reviews.map((review) => (
        <li key={review.id} className="py-4 first:pt-0">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="min-w-0 font-semibold wrap-anywhere">{review.reviewer_name}</span>
            <Stars rating={review.rating} />
            <time dateTime={review.created_at} className="text-sm text-muted-foreground">
              {formatMonth(review.created_at)}
            </time>
          </div>
          {review.comment ? (
            <p className="mt-1.5 max-w-prose text-sm leading-relaxed wrap-anywhere whitespace-pre-line">
              {review.comment}
            </p>
          ) : null}
        </li>
      ))}
    </ul>
  );
}
