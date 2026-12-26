import type { paths } from "@/api/schema";
import { slugLabel } from "@/lib/format";

import type { TourFeature } from "./api";

export type FeatureKey = NonNullable<
  NonNullable<paths["/api/v1/tours"]["get"]["parameters"]["query"]>["features"]
>[number];

/**
 * The features that the API takes as a filter, to ignore others in an address. The type makes this
 * complete: a new one in backend/app/tour_features.py doesn't compile until it is here too. Their
 * names, order and groups come from the API.
 */
const KNOWN: Record<FeatureKey, true> = {
  hotel_pickup: true,
  hotel_dropoff: true,
  airport_pickup: true,
  air_conditioned: true,
  family_friendly: true,
  good_for_seniors: true,
  beginner_friendly: true,
  solo_travelers: true,
  pets_allowed: true,
  wheelchair_accessible: true,
  little_walking: true,
  toilets_on_the_way: true,
  private_tour: true,
  english_guide: true,
  arabic_guide: true,
};
const KEYS = Object.keys(KNOWN) as FeatureKey[];

export function isFeature(key: string): key is FeatureKey {
  return Object.hasOwn(KNOWN, key);
}

/** The known ones, each once and always in the same order, so that one search has one address. */
export function knownFeatures(keys: readonly string[]): FeatureKey[] {
  return KEYS.filter((key) => keys.includes(key));
}

/** The name of a feature, also while the list isn't there. */
export function featureName(list: readonly TourFeature[] | undefined, key: string): string {
  return list?.find((feature) => feature.key === key)?.label ?? slugLabel(key.replaceAll("_", "-"));
}

const GROUPS: readonly [TourFeature["group"], string][] = [
  ["transport", "Transport"],
  ["audience", "Who it suits"],
  ["comfort", "Access and comfort"],
  ["guide", "Group and guide"],
];

/** The list under the headings that people see, without the empty ones. */
export function featureGroups(
  list: readonly TourFeature[],
): { title: string; features: TourFeature[] }[] {
  return GROUPS.map(([group, title]) => ({
    title,
    features: list.filter((feature) => feature.group === group),
  })).filter(({ features }) => features.length > 0);
}
