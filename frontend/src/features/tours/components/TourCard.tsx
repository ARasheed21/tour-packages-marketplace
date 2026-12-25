import { Clock, MapPin } from "lucide-react";
import { Link } from "react-router";

import { Skeleton } from "@/components/ui/states";
import { formatDays, formatPrice } from "@/lib/format";

import type { TourCardData } from "../api";
import { tourPath } from "../paths";
import { listedPrice } from "../price";
import { CardRating } from "./Rating";
import { PHOTO_SIZES } from "./photo-sizes";
import { TourPhoto } from "./TourPhoto";

/** The link covers the whole card, but a screen reader hears only the title as its name. */
const coveringLink =
  "after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring";

export function TourCard({
  tour,
  heading: Heading = "h3",
}: {
  tour: TourCardData;
  heading?: "h2" | "h3";
}) {
  return (
    <article className="relative flex h-full flex-col rounded-card border border-border bg-surface shadow-card transition-shadow hover:shadow-raised">
      <div className="aspect-4/3 overflow-hidden rounded-t-card">
        <TourPhoto photo={tour.cover_image} sizes={PHOTO_SIZES.card} alt="" />
      </div>
      <div className="flex flex-1 flex-col p-4">
        <p className="flex items-center gap-1.5 text-sm text-muted-foreground">
          <MapPin className="size-4 shrink-0" aria-hidden />
          <span className="truncate">{tour.destination.name}</span>
        </p>
        <Heading className="mt-1 line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
          <Link to={tourPath(tour)} className={`${coveringLink} after:rounded-card`}>
            {tour.title}
          </Link>
        </Heading>
        <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
          <span className="inline-flex items-center gap-1.5 text-sm">
            <Clock className="size-4 text-muted-foreground" aria-hidden />
            {formatDays(tour.duration_days)}
          </span>
          <CardRating average={tour.average_rating} count={tour.review_count} />
        </div>
        <p className="mt-auto pt-4 text-sm text-muted-foreground">
          {tour.prices_differ ? "From " : null}
          <span className="text-lg font-bold text-accent-text">
            {formatPrice(listedPrice(tour), tour.currency)}
          </span>{" "}
          per person
        </p>
      </div>
    </article>
  );
}

/** The large photo card for featured tours. Title and price sit on the photo at all times. */
export function FeaturedTourCard({ tour, eager }: { tour: TourCardData; eager?: boolean }) {
  return (
    <article className="relative isolate flex h-72 flex-col justify-end overflow-hidden rounded-panel text-white shadow-raised sm:h-80">
      <TourPhoto
        photo={tour.cover_image}
        sizes={PHOTO_SIZES.featured}
        alt=""
        eager={eager ?? false}
        className="absolute inset-0 -z-20"
      />
      <div
        aria-hidden
        className="absolute inset-0 -z-10 bg-linear-to-t from-[rgb(0_20_40/0.88)] via-[rgb(0_20_40/0.45)] to-transparent"
      />
      <div className="p-5">
        <h3 className="line-clamp-2 text-xl leading-snug font-semibold wrap-anywhere text-white">
          <Link
            to={tourPath(tour)}
            className={`${coveringLink} after:rounded-panel focus-visible:after:-outline-offset-4 focus-visible:after:outline-white`}
          >
            {tour.title}
          </Link>
        </h3>
        <p className="mt-1.5 text-sm text-white/90">
          {tour.destination.name}, {formatDays(tour.duration_days)}
        </p>
        <p className="mt-2 text-sm text-white/90">
          {tour.prices_differ ? "From " : null}
          <span className="text-lg font-bold text-accent">
            {formatPrice(listedPrice(tour), tour.currency)}
          </span>{" "}
          per person
        </p>
      </div>
    </article>
  );
}

export function TourCardSkeleton() {
  return (
    <div className="overflow-hidden rounded-card border border-border bg-surface">
      <Skeleton className="aspect-4/3 rounded-none" />
      <div className="grid gap-3 p-4">
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="h-5 w-4/5" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="mt-2 h-6 w-2/5" />
      </div>
    </div>
  );
}
