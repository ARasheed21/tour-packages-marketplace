import { Section } from "@/components/ui/section";
import { Details } from "@/features/bookings/components/Details";
import { formatDays, formatPrice, zoneLabel } from "@/lib/format";

import type { OwnTour } from "../api";
import { OLD_TEXT_NOTE } from "./TourCancellation";

/** Everything a provider wrote about a tour, without a form. */
export function TourFacts({
  tour,
  withPolicy = true,
}: {
  tour: OwnTour;
  /** Off where the policy has a section of its own. */
  withPolicy?: boolean;
}) {
  return (
    <Section title="Details">
      <Details
        rows={[
          ["Short description", tour.short_description],
          ["Type of tour", tour.category?.name],
          ["Destination", tour.destination?.name],
          ["Full description", tour.description],
          ["Length", tour.duration_days === null ? null : formatDays(tour.duration_days)],
          ["Largest group", tour.max_group_size],
          ["Meeting point", tour.meeting_point],
          ["Time zone", tour.time_zone ? zoneLabel(tour.time_zone) : null],
          ["Usual start time", tour.default_start_time],
          [
            "Price per person",
            tour.price_per_person === null
              ? null
              : formatPrice(tour.price_per_person, tour.currency),
          ],
          ["Included", tour.included_items.join("\n")],
          ["Not included", tour.excluded_items.join("\n")],
          [
            "Cancellation policy",
            withPolicy && tour.cancellation_terms
              ? `${tour.cancellation_terms.name}. ${tour.cancellation_terms.description}`
              : null,
          ],
          [
            "Old cancellation text",
            withPolicy && tour.cancellation_policy
              ? `${tour.cancellation_policy}\n\n${OLD_TEXT_NOTE}`
              : null,
          ],
        ]}
      />
    </Section>
  );
}
