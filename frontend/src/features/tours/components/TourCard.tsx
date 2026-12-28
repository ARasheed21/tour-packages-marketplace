import { Link } from "react-router";

import { Skeleton } from "@/components/ui/states";
import { formatDays, formatPrice } from "@/lib/format";

import type { TourCardData } from "../api";
import { tourPath } from "../paths";
import { listedPrice } from "../price";
import { ApprovedProvider } from "./ApprovedProvider";
import { PHOTO_SIZES } from "./photo-sizes";
import { NewBadge, Rating } from "./Rating";
import { TourPhoto } from "./TourPhoto";

/** The link covers the whole card, but a screen reader hears only the title as its name. */
const coveringLink =
  "after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring";

export function TourCard({
  tour,
  month,
  notConfirmed = [],
  heading: Heading = "h3",
}: {
  tour: TourCardData;
  /** The month somebody looks for. The tour's page opens with it. */
  month?: string | null;
  /** The names of the wished-for features that the provider hasn't answered. */
  notConfirmed?: readonly string[];
  heading?: "h2" | "h3";
}) {
  return (
    <article className="group relative">
      <div className="relative aspect-4/3 overflow-hidden rounded-card">
        <TourPhoto
          photo={tour.cover_image}
          sizes={PHOTO_SIZES.card}
          alt=""
          className="transition-transform duration-300 group-hover:scale-[1.03]"
        />
        {tour.review_count === 0 ? <NewBadge className="absolute top-3 left-3" /> : null}
      </div>
      <p className="mt-3 text-sm wrap-anywhere text-muted-foreground">
        {tour.destination.name}, {formatDays(tour.duration_days)}
      </p>
      <Heading className="mt-0.5 line-clamp-2 text-lg leading-snug font-semibold wrap-anywhere">
        <Link to={tourPath(tour, { month })} className={`${coveringLink} after:rounded-card`}>
          {tour.title}
        </Link>
      </Heading>
      <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1">
        <ApprovedProvider name={tour.provider.business_name} />
        {tour.review_count > 0 ? (
          <Rating average={tour.average_rating} count={tour.review_count} />
        ) : null}
      </div>
      <p className="mt-2 text-sm text-muted-foreground">
        {tour.prices_differ ? "From " : null}
        <span className="text-[1.1875rem] font-bold text-accent-text">
          {formatPrice(listedPrice(tour), tour.currency)}
        </span>{" "}
        per person
      </p>
      {notConfirmed.map((name) => (
        <p key={name} className="mt-1 text-xs text-muted-foreground">
          {name} not confirmed
        </p>
      ))}
    </article>
  );
}

/** The large photo card for featured tours. Title and price sit on the photo at all times. */
export function FeaturedTourCard({ tour }: { tour: TourCardData }) {
  return (
    <article className="relative isolate flex h-72 flex-col justify-end overflow-hidden rounded-panel text-white shadow-raised sm:h-80">
      <TourPhoto
        photo={tour.cover_image}
        sizes={PHOTO_SIZES.featured}
        alt=""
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
    <div>
      <Skeleton className="aspect-4/3 rounded-card" />
      <div className="mt-3 grid gap-2">
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="h-6 w-4/5" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="mt-1 h-6 w-2/5" />
      </div>
    </div>
  );
}
