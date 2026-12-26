import type { components, paths } from "@/api/schema";
import { formatMonth } from "@/lib/format";
import { comingMonths, readMonth } from "@/lib/months";

import { type FeatureKey, knownFeatures } from "./features";

export type ApiQuery = NonNullable<paths["/api/v1/tours"]["get"]["parameters"]["query"]>;
export type TourSort = components["schemas"]["TourSort"];

export const SORTS: { value: TourSort; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "popularity", label: "Most booked" },
  { value: "rating", label: "Highest rated" },
  { value: "price_asc", label: "Lowest price" },
  { value: "price_desc", label: "Highest price" },
];

export const LENGTHS = [
  { value: "1", label: "1 day", min: 1, max: 1 },
  { value: "2-3", label: "2 to 3 days", min: 2, max: 3 },
  { value: "4-7", label: "4 to 7 days", min: 4, max: 7 },
  { value: "8+", label: "8 days or more", min: 8, max: undefined },
] as const;

export const RATINGS = [
  { value: "4.5", label: "4.5 and up" },
  { value: "4", label: "4 and up" },
  { value: "3", label: "3 and up" },
] as const;

/** This month to the same one next year. A tour's own page also shows its dates after that. */
export function monthOptions(): { value: string; label: string }[] {
  return comingMonths(13).map((month) => ({ value: month, label: formatMonth(month) }));
}

/** What a visitor is looking for. It lives in the page's address, so it can be shared. */
export interface TourFilters {
  q: string | null;
  destination: string | null;
  category: string | null;
  /** Such as "2027-03": tours with a date in it that can be booked. */
  month: string | null;
  minPrice: string | null;
  maxPrice: string | null;
  length: string | null;
  minRating: string | null;
  /** Tours whose provider confirmed all of them. */
  features: FeatureKey[];
  sort: TourSort;
}

export const NO_FILTERS: TourFilters = {
  q: null,
  destination: null,
  category: null,
  month: null,
  minPrice: null,
  maxPrice: null,
  length: null,
  minRating: null,
  features: [],
  sort: "newest",
};

export const MAX_QUERY_LENGTH = 100;
const MAX_PRICE = 99_999_999;
const SLUG = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;
const PRICE = /^\d{1,8}(?:\.\d{1,2})?$/;

export function isPrice(value: string): boolean {
  return PRICE.test(value) && Number(value) <= MAX_PRICE;
}

function slug(value: string | null): string | null {
  return value && value.length <= 80 && SLUG.test(value) ? value : null;
}

function oneOf<T extends string>(value: string | null, options: readonly { value: T }[]): T | null {
  return options.find((option) => option.value === value)?.value ?? null;
}

function price(value: string | null): string | null {
  return value && isPrice(value) ? value : null;
}

/** Counts an emoji as one character, as the API does. Half an emoji can't be sent, so it goes. */
function searchText(value: string | null): string | null {
  const clean = (value ?? "").replaceAll(/\0|\p{Surrogate}/gu, "").trim();
  return Array.from(clean).slice(0, MAX_QUERY_LENGTH).join("").trim() || null;
}

/** Reads the filters from an address. Anything the API would refuse is ignored. */
export function readFilters(params: URLSearchParams): TourFilters {
  return {
    q: searchText(params.get("q")),
    destination: slug(params.get("destination")),
    category: slug(params.get("category")),
    month: readMonth(params.get("month")),
    minPrice: price(params.get("min_price")),
    maxPrice: price(params.get("max_price")),
    length: oneOf(params.get("length"), LENGTHS),
    minRating: oneOf(params.get("min_rating"), RATINGS),
    features: knownFeatures(params.getAll("features")),
    sort: oneOf(params.get("sort"), SORTS) ?? NO_FILTERS.sort,
  };
}

/** The address for these filters, without the ones that are not set. */
export function writeFilters(filters: TourFilters): URLSearchParams {
  const params = new URLSearchParams();
  const entries: [string, string | null][] = [
    ["q", filters.q],
    ["destination", filters.destination],
    ["category", filters.category],
    ["month", filters.month],
    ["min_price", filters.minPrice],
    ["max_price", filters.maxPrice],
    ["length", filters.length],
    ["min_rating", filters.minRating],
    ...filters.features.map((key): [string, string] => ["features", key]),
    ["sort", filters.sort === NO_FILTERS.sort ? null : filters.sort],
  ];
  for (const [key, value] of entries) if (value) params.append(key, value);
  return params;
}

export function toApiQuery(filters: TourFilters): ApiQuery {
  const query: ApiQuery = { sort: filters.sort };
  if (filters.q) query.q = filters.q;
  if (filters.destination) query.destination = filters.destination;
  if (filters.category) query.category = filters.category;
  if (filters.month) query.month = filters.month;
  if (filters.minPrice) query.min_price = filters.minPrice;
  if (filters.maxPrice) query.max_price = filters.maxPrice;
  if (filters.minRating) query.min_rating = filters.minRating;
  if (filters.features.length) query.features = filters.features;
  const length = LENGTHS.find((option) => option.value === filters.length);
  if (length) {
    query.min_duration = length.min;
    if (length.max) query.max_duration = length.max;
  }
  return query;
}

/** How many filters of the filter panel are on. The search text has its own field. */
export function activeFilterCount(filters: TourFilters): number {
  const single = [
    filters.destination,
    filters.category,
    filters.month,
    filters.minPrice ?? filters.maxPrice,
    filters.length,
    filters.minRating,
  ].filter(Boolean);
  return single.length + filters.features.length;
}
