import type { UseQueryOptions } from "@tanstack/react-query";

import {
  categoriesQuery,
  type Category,
  createCategory,
  createDestination,
  destinationsQuery,
  updateCategory,
  updateDestination,
} from "../api";

/** A category, or a destination, which also has a country. */
export type Entry = Category & { country_code?: string };
export type EntryChanges = Partial<Omit<Entry, "id">>;

export interface Kind {
  one: string;
  many: string;
  title: string;
  description: string;
  nameMax: number;
  hasCountry: boolean;
  query: Pick<UseQueryOptions<Entry[]>, "queryKey" | "queryFn">;
  /** Changes the one given, or adds a new one. */
  save: (id: string | null, changes: EntryChanges) => Promise<Entry>;
}

export const CATEGORIES: Kind = {
  one: "category",
  many: "categories",
  title: "Categories",
  description: "The types of tour that providers choose from and travelers filter by.",
  nameMax: 80,
  hasCountry: false,
  query: categoriesQuery as Kind["query"],
  save: (id, changes) =>
    id
      ? updateCategory(id, changes)
      : createCategory(changes as Parameters<typeof createCategory>[0]),
};

export const DESTINATIONS: Kind = {
  one: "destination",
  many: "destinations",
  title: "Destinations",
  description: "The places that providers choose from and travelers filter by.",
  nameMax: 120,
  hasCountry: true,
  query: destinationsQuery as Kind["query"],
  save: (id, changes) =>
    id
      ? updateDestination(id, changes)
      : createDestination(changes as Parameters<typeof createDestination>[0]),
};
