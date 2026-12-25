import { useQuery } from "@tanstack/react-query";
import { useId } from "react";

import { type Tour, tourRowQuery } from "../api";
import { TourCard } from "./TourCard";

const SHOWN = 3;

/** Other tours in the same place. Left out when there are none, or when they don't load. */
export function MoreTours({ tour }: { tour: Tour }) {
  const titleId = useId();
  // One more than shown, because the tour of this page can be among them.
  const { data } = useQuery(
    tourRowQuery({ destination: tour.destination.slug, sort: "popularity", limit: SHOWN + 1 }),
  );
  const others = data?.filter(({ id }) => id !== tour.id).slice(0, SHOWN);
  if (!others?.length) return null;
  return (
    <div className="bg-band">
      <section aria-labelledby={titleId} className="mx-auto max-w-page px-4 py-11 sm:px-6 md:py-16">
        <h2
          id={titleId}
          className="mb-5 text-[clamp(1.5rem,3vw,2.25rem)] leading-tight font-bold wrap-anywhere md:mb-7"
        >
          More tours in {tour.destination.name}
        </h2>
        <ul className="grid gap-x-7 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {others.map((other) => (
            <li key={other.id}>
              <TourCard tour={other} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
