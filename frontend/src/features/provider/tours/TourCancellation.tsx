import { Quote, Section } from "@/components/ui/section";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";

import type { OwnTour } from "../api";

export const OLD_TEXT_NOTE =
  "Travelers don't see this text any more. The policy counts for every new booking.";

/** The policy of a tour, and what the provider wrote before there were policies. */
export function TourCancellation({ tour }: { tour: OwnTour }) {
  const { cancellation_terms: terms, cancellation_policy: old } = tour;
  if (!terms) return null;
  return (
    <Section title="Cancellation">
      <CancellationTerms terms={terms} />
      {old ? (
        <>
          <p className="mt-4 text-sm text-muted-foreground">{OLD_TEXT_NOTE}</p>
          <Quote title="Your old cancellation text">{old}</Quote>
        </>
      ) : null}
    </Section>
  );
}
