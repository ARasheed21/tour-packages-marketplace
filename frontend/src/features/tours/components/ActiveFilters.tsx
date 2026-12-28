import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useEffect, useRef } from "react";

import { formatMonth, formatPrice, formatTravelers, slugLabel } from "@/lib/format";

import { categoriesQuery, destinationsQuery, tourFeaturesQuery } from "../api";
import { featureName } from "../features";
import { lengthLabel, NO_FILTERS, ratingLabel, type TourFilters } from "../search";

function priceLabel(min: string | null, max: string | null): string | null {
  const usd = (value: string) => formatPrice(value, "USD");
  if (min && max) return `${usd(min)} to ${usd(max)}`;
  if (min) return `From ${usd(min)}`;
  return max ? `Up to ${usd(max)}` : null;
}

/** One button per active filter. Pressing it takes that filter away. */
export function ActiveFilters({
  filters,
  onChange,
  onEmptied,
}: {
  filters: TourFilters;
  onChange: (patch: Partial<TourFilters>) => void;
  /** The last button has gone, and the keyboard was on it. */
  onEmptied: () => void;
}) {
  const destinations = useQuery(destinationsQuery);
  const categories = useQuery(categoriesQuery);
  const features = useQuery(tourFeaturesQuery);
  const nameOf = (items: { slug: string; name: string }[] | undefined, slug: string | null) =>
    slug ? (items?.find((item) => item.slug === slug)?.name ?? slugLabel(slug)) : null;

  const chips: { label: string | null | undefined; clear: Partial<TourFilters> }[] = [
    { label: filters.words ? `“${filters.words}”` : null, clear: { words: "" } },
    { label: filters.q ? `“${filters.q}”` : null, clear: { q: null } },
    { label: nameOf(destinations.data, filters.destination), clear: { destination: null } },
    { label: nameOf(categories.data, filters.category), clear: { category: null } },
    { label: filters.month ? formatMonth(filters.month) : null, clear: { month: null } },
    { label: filters.length ? lengthLabel(filters.length) : null, clear: { length: null } },
    {
      label: priceLabel(filters.minPrice, filters.maxPrice),
      clear: { minPrice: null, maxPrice: null },
    },
    {
      label: filters.groupSize ? formatTravelers(Number(filters.groupSize)) : null,
      clear: { groupSize: null },
    },
    {
      label: filters.minRating ? `Rated ${ratingLabel(filters.minRating)}` : null,
      clear: { minRating: null },
    },
    ...filters.features.map((key) => ({
      label: featureName(features.data, key),
      clear: { features: filters.features.filter((other) => other !== key) },
    })),
  ];
  const active = chips.filter((chip) => chip.label);

  // The pressed button disappears. The keyboard carries on at the one that takes its place.
  const row = useRef<HTMLDivElement>(null);
  const removedAt = useRef<number | null>(null);
  useEffect(() => {
    if (removedAt.current === null) return;
    const left = row.current?.querySelectorAll<HTMLElement>("[data-chip]") ?? [];
    const next = left[Math.min(removedAt.current, left.length - 1)];
    removedAt.current = null;
    if (next) next.focus();
    else onEmptied();
  }, [active.length, onEmptied]);

  if (active.length === 0) return null;

  return (
    <div ref={row} className="flex flex-wrap items-center gap-2">
      {active.map(({ label, clear }, index) => (
        <button
          key={label}
          type="button"
          data-chip
          onClick={() => {
            removedAt.current = index;
            onChange(clear);
          }}
          aria-label={`Remove filter: ${label ?? ""}`}
          className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-primary/20 bg-primary-soft py-1.5 pr-2.5 pl-3.5 text-sm font-medium text-primary hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          <span className="truncate">{label}</span>
          <X className="size-3.5 shrink-0" aria-hidden />
        </button>
      ))}
      <button
        type="button"
        onClick={() => {
          removedAt.current = 0;
          onChange({ ...NO_FILTERS, sort: filters.sort });
        }}
        className="rounded-control px-2 py-1.5 text-sm font-semibold text-primary underline-offset-4 hover:underline focus-visible:outline-2"
      >
        Clear all
      </button>
    </div>
  );
}
