import type { components, paths } from "@/api/schema";
import { formatDays, formatMonth } from "@/lib/format";
import { comingMonths, readMonth } from "@/lib/months";

import { type FeatureKey, knownFeatures } from "./features";
import { listedPrice } from "./price";

export type ApiQuery = NonNullable<paths["/api/v1/tours"]["get"]["parameters"]["query"]>;
export type SearchQuery = NonNullable<paths["/api/v1/search/tours"]["get"]["parameters"]["query"]>;
export type TourSort = components["schemas"]["TourSort"];
type Understood = components["schemas"]["UnderstoodOut"];
/** "best": how well a tour matches the sentence. Only a search with a sentence has that. */
export type Sort = TourSort | "best";

export const SORTS: { value: Sort; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "popularity", label: "Most booked" },
  { value: "rating", label: "Highest rated" },
  { value: "price_asc", label: "Lowest price" },
  { value: "price_desc", label: "Highest price" },
];

/** For the tours that a sentence found. They are all here already, so the browser sorts them. */
export const FOUND_SORTS: typeof SORTS = [
  { value: "best", label: "Best match" },
  ...SORTS.filter(({ value }) => value !== "popularity"),
];

const MAX_DAYS = 365;

/** From and to how many days. A sentence can ask for others than the ones to choose from. */
function lengthRange(length: string | null): { min?: number; max?: number } {
  const [, only, from, to, least] =
    /^(?:(\d{1,3})|(\d{1,3})?-(\d{1,3})|(\d{1,3})\+)$/.exec(length ?? "") ?? [];
  const days = (text: string | undefined) => (text ? Number(text) : undefined);
  return { min: days(only ?? from ?? least), max: days(only ?? to) };
}

/** Such as "3", "2-3", "-5" for up to five days or "8+": the same length is always the same text. */
function lengthOf(min: number | null | undefined, max: number | null | undefined): string | null {
  const from = min && min > 1 ? min : null;
  const to = max && max < MAX_DAYS ? max : null;
  if (to) return to === (from ?? 1) ? `${to}` : `${from ?? ""}-${to}`;
  return from ? `${from}+` : null;
}

export function lengthLabel(length: string): string {
  const { min, max } = lengthRange(length);
  if (!max) return `${formatDays(min ?? 1)} or more`;
  if (min === max) return formatDays(max);
  return min ? `${min} to ${formatDays(max)}` : `Up to ${formatDays(max)}`;
}

export const LENGTHS = ["1", "2-3", "4-7", "8+"].map((value) => ({
  value,
  label: lengthLabel(value),
}));

export const ratingLabel = (rating: string) => `${rating} and up`;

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
  /** A sentence, as it was typed. What it means is in the answer. */
  ask: string | null;
  /**
   * What is left to look for in the tours' texts after a sentence was understood and somebody
   * changed its filters. Then these are the filters, and nothing is read from the words. "" when
   * the sentence was all filters.
   */
  words: string | null;
  /** The plain search in titles and places, of links from before there were sentences. */
  q: string | null;
  destination: string | null;
  category: string | null;
  /** Such as "2027-03": tours with a date in it that can be booked. */
  month: string | null;
  minPrice: string | null;
  maxPrice: string | null;
  length: string | null;
  minRating: string | null;
  /** How many people travel. Only a sentence sets it. */
  groupSize: string | null;
  /** Tours whose provider confirmed all of them. With a sentence: wished for. */
  features: FeatureKey[];
  sort: Sort;
}

export const NO_FILTERS: TourFilters = {
  ask: null,
  words: null,
  q: null,
  destination: null,
  category: null,
  month: null,
  minPrice: null,
  maxPrice: null,
  length: null,
  minRating: null,
  groupSize: null,
  features: [],
  sort: "newest",
};

/** Whether this is a search with a sentence, and not the plain list. */
export function isSentence({ ask, words }: Pick<TourFilters, "ask" | "words">): boolean {
  return ask !== null || words !== null;
}

/** The orders there are, with the usual one first. */
export function sortsFor(filters: Pick<TourFilters, "ask" | "words">): typeof SORTS {
  return isSentence(filters) ? FOUND_SORTS : SORTS;
}

export const MAX_SENTENCE_LENGTH = 200;
export const SENTENCE_EXAMPLE = "Try: a family desert trip under $200 with hotel pickup";
const MAX_QUERY_LENGTH = 100;
const MAX_GROUP = 1000;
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

function rating(value: string | null): string | null {
  return value && /^[1-5](?:\.\d{1,2})?$/.test(value) && Number(value) <= 5
    ? String(Number(value))
    : null;
}

function group(value: string | null): string | null {
  const people = /^\d{1,4}$/.test(value ?? "") ? Number(value) : 0;
  return people >= 1 && people <= MAX_GROUP ? String(people) : null;
}

function days(value: string | null): string | null {
  const { min, max } = lengthRange(value);
  return [min, max].some((n) => n === 0 || (n ?? 0) > MAX_DAYS) ? null : lengthOf(min, max);
}

/** Counts an emoji as one character, as the API does. Half an emoji can't be sent, so it goes. */
function searchText(value: string | null, longest: number): string | null {
  const clean = (value ?? "").replaceAll(/\0|\p{Surrogate}/gu, "").trim();
  return Array.from(clean).slice(0, longest).join("").trim() || null;
}

/**
 * Without a mark of a search that has nothing left to look for, and in an order that there is.
 * One search has one address.
 */
function tidied(filters: TourFilters): TourFilters {
  const words = filters.words === "" && !isFiltered(filters) ? null : filters.words;
  const sorts = sortsFor({ ...filters, words });
  const sort = sorts.find(({ value }) => value === filters.sort) ?? sorts[0];
  return { ...filters, words, sort: sort?.value ?? NO_FILTERS.sort };
}

/** Reads the filters from an address. Anything the API would refuse is ignored. */
export function readFilters(params: URLSearchParams): TourFilters {
  const ask = searchText(params.get("ask"), MAX_SENTENCE_LENGTH);
  const given = params.get("words");
  const words =
    ask === null && given !== null ? (searchText(given, MAX_SENTENCE_LENGTH) ?? "") : null;
  return tidied({
    ask,
    words,
    q: isSentence({ ask, words }) ? null : searchText(params.get("q"), MAX_QUERY_LENGTH),
    destination: slug(params.get("destination")),
    category: slug(params.get("category")),
    month: readMonth(params.get("month")),
    minPrice: price(params.get("min_price")),
    maxPrice: price(params.get("max_price")),
    length: days(params.get("length")),
    minRating: rating(params.get("min_rating")),
    groupSize: group(params.get("group_size")),
    features: knownFeatures(params.getAll("features")),
    sort: oneOf(params.get("sort"), [...SORTS, ...FOUND_SORTS]) ?? "best",
  });
}

/** The address for these filters, without the ones that are not set. */
export function writeFilters(given: TourFilters): URLSearchParams {
  const filters = tidied(given);
  const params = new URLSearchParams();
  const entries: [string, string | null][] = [
    ["ask", filters.ask],
    ["q", filters.q],
    ["destination", filters.destination],
    ["category", filters.category],
    ["month", filters.month],
    ["min_price", filters.minPrice],
    ["max_price", filters.maxPrice],
    ["length", filters.length],
    ["group_size", filters.groupSize],
    ["min_rating", filters.minRating],
    ...filters.features.map((key): [string, string] => ["features", key]),
    ["sort", filters.sort === sortsFor(filters)[0]?.value ? null : filters.sort],
  ];
  // Also when it is empty: it says that these filters come from a sentence.
  if (filters.words !== null) params.append("words", filters.words);
  for (const [key, value] of entries) if (value) params.append(key, value);
  return params;
}

/** The filters that both searches take. */
function toConditions(filters: TourFilters) {
  const { min, max } = lengthRange(filters.length);
  return {
    ...(filters.destination && { destination: filters.destination }),
    ...(filters.category && { category: filters.category }),
    ...(filters.month && { month: filters.month }),
    ...(filters.minPrice && { min_price: filters.minPrice }),
    ...(filters.maxPrice && { max_price: filters.maxPrice }),
    ...(filters.minRating && { min_rating: filters.minRating }),
    ...(filters.groupSize && { group_size: Number(filters.groupSize) }),
    ...(filters.features.length && { features: filters.features }),
    ...(min && { min_duration: min }),
    ...(max && { max_duration: max }),
  };
}

/** For the plain list. */
export function toApiQuery(filters: TourFilters): ApiQuery {
  const sort = filters.sort === "best" ? "newest" : filters.sort;
  return { sort, ...(filters.q && { q: filters.q }), ...toConditions(filters) };
}

/** For a search with a sentence. The order isn't part of it. */
export function toSearchQuery(filters: TourFilters): SearchQuery {
  const query: SearchQuery = toConditions(filters);
  if (filters.words) query.words = filters.words;
  if (filters.ask) {
    query.q = filters.ask;
    if (filters.length) {
      // What was chosen wins over the sentence. With one end missing, the sentence would set it.
      query.min_duration ??= 1;
      query.max_duration ??= MAX_DAYS;
    }
  }
  return query;
}

/** The filters to show and to change once a sentence is understood, in place of the sentence. */
export function withUnderstood(filters: TourFilters, understood: Understood): TourFilters {
  const dollars = (value: string | null | undefined) => price(value?.replace(/\.0+$/, "") ?? null);
  return {
    ask: null,
    words: understood.words,
    q: null,
    destination: understood.destination ?? null,
    category: understood.category ?? null,
    month: understood.month ?? null,
    minPrice: dollars(understood.min_price),
    maxPrice: dollars(understood.max_price),
    length: lengthOf(understood.min_duration, understood.max_duration),
    minRating: understood.min_rating ? String(understood.min_rating) : null,
    groupSize: understood.group_size ? String(understood.group_size) : null,
    features: knownFeatures(understood.features),
    sort: filters.sort,
  };
}

type Sorted = Pick<
  components["schemas"]["TourCardOut"],
  "published_at" | "average_rating" | "price_per_person" | "from_price"
>;

const ORDERS: Partial<Record<Sort, (a: Sorted, b: Sorted) => number>> = {
  newest: (a, b) => Date.parse(b.published_at) - Date.parse(a.published_at),
  rating: (a, b) => Number(b.average_rating) - Number(a.average_rating),
  price_asc: (a, b) => Number(listedPrice(a)) - Number(listedPrice(b)),
  price_desc: (a, b) => Number(listedPrice(b)) - Number(listedPrice(a)),
};

/** Of equal ones the better match stays first. */
export function sortFound<T extends Sorted>(tours: readonly T[], sort: Sort): T[] {
  const order = ORDERS[sort];
  return order ? [...tours].sort(order) : [...tours];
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

/** Whether anything narrows the tours, apart from the text. */
export function isFiltered(filters: TourFilters): boolean {
  return activeFilterCount(filters) > 0 || filters.groupSize !== null;
}
