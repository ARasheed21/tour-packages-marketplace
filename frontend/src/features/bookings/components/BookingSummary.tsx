import type { ReactNode } from "react";

import { Card } from "@/components/ui/card";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";
import type { Tour, TourDate } from "@/features/tours/api";
import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { bookablePrice, priceOf } from "@/features/tours/price";
import { TourStart } from "@/components/time/tour-start";
import { formatPrice, formatTravelers, totalPrice } from "@/lib/format";

import { TRAVELER_COUNT } from "../schemas";

/** What is being asked for and what it costs, with the button that sends it. */
export function BookingSummary({
  tour,
  date,
  dates,
  typedCount,
  children,
}: {
  tour: Tour;
  date: TourDate | null;
  /** All that are offered, for the price before one is chosen. */
  dates: TourDate[];
  typedCount: string;
  children: ReactNode;
}) {
  const count = TRAVELER_COUNT.test(typedCount.trim()) ? Number(typedCount) : null;
  const price = priceOf(tour, date);
  const total = date && count ? totalPrice(price, count) : null;
  const lowest = bookablePrice(tour, dates);
  return (
    <aside aria-label="Summary" className="min-w-0 lg:sticky lg:top-20">
      <Card className="overflow-hidden">
        <div className="aspect-3/2 max-lg:hidden">
          <TourPhoto photo={tour.images[0]} sizes={PHOTO_SIZES.row} alt="" />
        </div>
        <div className="grid gap-4 p-5">
          <div>
            <p className="font-semibold wrap-anywhere text-heading">{tour.title}</p>
            <p className="text-sm wrap-anywhere text-muted-foreground">
              {tour.provider.business_name}
            </p>
            <p className="mt-2 text-sm">
              {date ? (
                <TourStart startsAt={date.starts_at} timeZone={date.time_zone} />
              ) : (
                "No date chosen yet"
              )}
            </p>
          </div>
          {/* Always there, because screen readers only read out what changes inside of it. */}
          <div className="border-t border-border pt-4 text-sm" aria-live="polite">
            {date ? null : (
              <p className="text-muted-foreground">
                {lowest.differs ? "From " : null}
                <span className="text-lg font-bold text-accent-text">
                  {formatPrice(lowest.price, tour.currency)}
                </span>{" "}
                per person
              </p>
            )}
            {total && count ? (
              <>
                <p className="text-muted-foreground">
                  {formatTravelers(count)}, {formatPrice(price, tour.currency)} each
                </p>
                <p className="mt-1 flex items-baseline justify-between gap-3">
                  <span className="font-semibold">Total</span>
                  <span className="text-2xl font-bold text-accent-text">
                    {formatPrice(total, tour.currency)}
                  </span>
                </p>
              </>
            ) : null}
          </div>
          {children}
          <p className="text-sm text-muted-foreground">
            You don't pay now, and nothing is booked until the provider accepts.
          </p>
          {tour.cancellation_terms ? (
            <section aria-label="Cancellation" className="border-t border-border pt-4 text-sm">
              <h2 className="mb-2 text-base font-semibold">Cancellation</h2>
              <CancellationTerms
                terms={tour.cancellation_terms}
                departure={
                  date ? { startsAt: date.starts_at, timeZone: date.time_zone } : undefined
                }
                price={total ? { total, currency: tour.currency } : undefined}
              />
              <p className="mt-3 text-muted-foreground">
                You can always cancel for free until the provider accepts.
              </p>
            </section>
          ) : null}
        </div>
      </Card>
    </aside>
  );
}
