import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";

import { formatPrice, slugLabel } from "@/lib/format";

import { categoriesQuery, destinationsQuery } from "../api";
import { LENGTHS, NO_FILTERS, RATINGS, type TourFilters } from "../search";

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
}: {
  filters: TourFilters;
  onChange: (patch: Partial<TourFilters>) => void;
}) {
  const destinations = useQuery(destinationsQuery);
  const categories = useQuery(categoriesQuery);
  const nameOf = (items: { slug: string; name: string }[] | undefined, slug: string | null) =>
    slug ? (items?.find((item) => item.slug === slug)?.name ?? slugLabel(slug)) : null;

  const rating = RATINGS.find((option) => option.value === filters.minRating);
  const chips: { label: string | null | undefined; clear: Partial<TourFilters> }[] = [
    { label: filters.q ? `“${filters.q}”` : null, clear: { q: null } },
    { label: nameOf(destinations.data, filters.destination), clear: { destination: null } },
    { label: nameOf(categories.data, filters.category), clear: { category: null } },
    {
      label: LENGTHS.find((option) => option.value === filters.length)?.label,
      clear: { length: null },
    },
    {
      label: priceLabel(filters.minPrice, filters.maxPrice),
      clear: { minPrice: null, maxPrice: null },
    },
    { label: rating ? `Rated ${rating.label}` : null, clear: { minRating: null } },
  ];
  const active = chips.filter((chip) => chip.label);
  if (active.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-2">
      {active.map(({ label, clear }) => (
        <button
          key={label}
          type="button"
          onClick={() => onChange(clear)}
          aria-label={`Remove filter: ${label ?? ""}`}
          className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-primary/20 bg-primary-soft py-1.5 pr-2.5 pl-3.5 text-sm font-medium text-primary hover:border-primary focus-visible:outline-2 focus-visible:outline-offset-2"
        >
          <span className="truncate">{label}</span>
          <X className="size-3.5 shrink-0" aria-hidden />
        </button>
      ))}
      <button
        type="button"
        onClick={() => onChange({ ...NO_FILTERS, sort: filters.sort })}
        className="rounded-control px-2 py-1.5 text-sm font-semibold text-primary underline-offset-4 hover:underline focus-visible:outline-2"
      >
        Clear all
      </button>
    </div>
  );
}
