import { useId } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/states";
import type { TourCardData } from "@/features/tours/api";
import { ApprovedProvider } from "@/features/tours/components/ApprovedProvider";
import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { Rating } from "@/features/tours/components/Rating";
import { FeaturedTourCard } from "@/features/tours/components/TourCard";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { tourPath } from "@/features/tours/paths";
import { listedPrice } from "@/features/tours/price";
import { cn } from "@/lib/cn";
import { formatDays, formatPrice } from "@/lib/format";

import { SECTION_TITLE } from "./titles";

/** The navy band: the first featured tour large, and the others as cards below it. */
export function FeaturedTours({ tours }: { tours: TourCardData[] | undefined }) {
  const titleId = useId();
  if (tours?.length === 0) return null;
  const [first, ...others] = tours ?? [];
  return (
    <section aria-labelledby={titleId} className="bg-primary text-white">
      <div className="mx-auto grid max-w-[1440px] lg:min-h-120 lg:grid-cols-[1.25fr_1fr]">
        <div className="relative h-65 sm:h-96 lg:h-auto">
          {first ? (
            <TourPhoto
              photo={first.cover_image}
              sizes={PHOTO_SIZES.featured}
              alt=""
              className="absolute inset-0"
            />
          ) : (
            <Skeleton className="absolute inset-0 rounded-none bg-white/10" />
          )}
        </div>
        <div className="flex flex-col justify-center gap-3.5 px-4 pt-7 pb-10 sm:px-6 lg:px-16 lg:py-14">
          <h2 id={titleId} className="text-[0.9375rem] font-semibold tracking-normal text-accent">
            {tours && others.length === 0 ? "Featured tour" : "Featured tours"}
          </h2>
          {first ? (
            <First tour={first} />
          ) : (
            <>
              <Skeleton className="h-10 w-4/5 bg-white/10" />
              <Skeleton className="h-12 bg-white/10" />
              <Skeleton className="h-12 w-1/2 bg-white/10" />
            </>
          )}
        </div>
      </div>
      {others.length ? (
        <div
          className={cn(
            "mx-auto grid max-w-page gap-5 px-4 pb-11 sm:px-6 lg:pt-11",
            others.length > 1 && "md:grid-cols-2",
          )}
        >
          {others.map((tour) => (
            <FeaturedTourCard key={tour.id} tour={tour} />
          ))}
        </div>
      ) : null}
    </section>
  );
}

function First({ tour }: { tour: TourCardData }) {
  return (
    <article className="grid gap-3.5">
      <h3 className={`${SECTION_TITLE} line-clamp-3 wrap-anywhere text-white`}>{tour.title}</h3>
      <p className="text-white/85">
        {tour.destination.name}, {formatDays(tour.duration_days)}
      </p>
      {tour.short_description ? (
        <p className="line-clamp-3 max-w-prose wrap-anywhere text-white/85">
          {tour.short_description}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
        <ApprovedProvider name={tour.provider.business_name} spelledOut onNavy />
        {tour.review_count > 0 ? (
          <Rating average={tour.average_rating} count={tour.review_count} />
        ) : null}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-7 gap-y-4">
        <p className="text-[0.9375rem] text-white/85">
          {tour.prices_differ ? "From " : null}
          <span className="text-3xl font-bold text-accent">
            {formatPrice(listedPrice(tour), tour.currency)}
          </span>{" "}
          per person
        </p>
        <Button
          asChild
          size="lg"
          variant="accent"
          className="font-bold focus-visible:outline-white"
        >
          <Link to={tourPath(tour)}>
            See the tour<span className="sr-only">: {tour.title}</span>
          </Link>
        </Button>
      </div>
    </article>
  );
}
