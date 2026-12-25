import { useQuery, useQueryClient } from "@tanstack/react-query";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Section } from "@/components/ui/section";
import { formatPrice } from "@/lib/format";

import { keepTour, type OwnTour, ownDatesQuery, setPrice } from "../api";
import { useCanSell } from "../use-profile";
import { priceField } from "./price-field";
import { isLowerPrice } from "./schema";

/** What a lower price can lead to when travelers already have places. */
export function LowerPrice() {
  return (
    <Alert>
      Travelers who can still cancel for free may cancel and book again at the lower price.
    </Alert>
  );
}

/** The price of a live tour. It changes at once, without a new approval. */
export function TourPrice({ tour }: { tour: OwnTour }) {
  const queryClient = useQueryClient();
  const canSell = useCanSell();
  const { data: dates } = useQuery(ownDatesQuery(tour.id));
  const { price_per_person: price, currency } = tour;
  if (price === null) return null;

  // Bookings on a date with a price of its own don't care. Not loaded yet: better one warning too
  // many than one too few.
  const booked =
    dates?.some(
      (date) =>
        date.price_per_person == null &&
        date.reserved_capacity > 0 &&
        new Date(date.starts_at) > new Date(),
    ) ?? true;
  return (
    <Section title="Price">
      <p>
        <span className="text-2xl font-bold text-accent-text">{formatPrice(price, currency)}</span>{" "}
        per person
      </p>
      <p className="mt-1 max-w-prose text-sm text-muted-foreground">
        {tour.from_price && Number(tour.from_price) !== Number(price)
          ? `Lists of tours show ${formatPrice(tour.from_price, currency)}, the lowest price of the dates that can be booked. `
          : null}
        A date can have a price of its own, on the page with the dates.
      </p>
      {canSell ? (
        <div className="mt-4">
          <ActionDialog
            label="Change price"
            confirmLabel="Save price"
            title="Change the price"
            description="Travelers see the new price within a minute. Dates with a price of their own keep it."
            notice={(typed) => (booked && isLowerPrice(typed, price) ? <LowerPrice /> : null)}
            field={priceField(price)}
            run={async (value) => keepTour(queryClient, await setPrice(tour.id, value))}
            onRefused={() => void queryClient.invalidateQueries({ queryKey: ["provider"] })}
          />
        </div>
      ) : null}
    </Section>
  );
}
