import { Link } from "react-router";

import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { formatDays, formatPrice } from "@/lib/format";

import type { OwnTour } from "../api";
import { ownDatesPath, ownTourPath } from "../paths";
import { listedAt } from "./status";
import { TourStatusBadge } from "./TourStatusBadge";

/** One of the provider's tours. The title's link covers the card; "Dates" lies above it. */
export function OwnTourRow({ tour }: { tour: OwnTour }) {
  const facts = [
    tour.destination?.name,
    tour.duration_days === null ? null : formatDays(tour.duration_days),
  ].filter(Boolean);
  return (
    <article className="relative flex gap-4 rounded-card border border-border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:items-center">
      <div className="size-20 shrink-0 overflow-hidden rounded-button sm:h-24 sm:w-32">
        <TourPhoto photo={tour.images[0]} sizes={PHOTO_SIZES.row} alt="" />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <h2 className="line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
            <Link
              to={ownTourPath(tour.id)}
              className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
            >
              {tour.title}
            </Link>
          </h2>
          {facts.length ? (
            <p className="mt-0.5 text-sm wrap-anywhere text-muted-foreground">{facts.join(", ")}</p>
          ) : null}
          <p className="mt-1 text-sm">
            {tour.price_per_person === null ? (
              <span className="text-muted-foreground">No price yet</span>
            ) : (
              <>
                <span className="font-semibold text-accent-text">
                  {formatPrice(tour.price_per_person, tour.currency)}
                </span>{" "}
                per person{listedAt(tour)}
              </>
            )}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 sm:flex-col sm:items-end">
          <TourStatusBadge status={tour.status} />
          <Link
            to={ownDatesPath(tour.id)}
            aria-label={`Dates of ${tour.title}`}
            className="relative z-10 rounded-control p-1 text-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            Dates
          </Link>
        </div>
      </div>
    </article>
  );
}
