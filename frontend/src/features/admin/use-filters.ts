import { useNavigate, useSearchParams } from "react-router";

import { isUuid } from "@/lib/uuid";

type Changes = Record<string, string | null>;

/** The filters of a list live in the address, so a reload or a shared link keeps them. */
export function useFilters() {
  const [params] = useSearchParams();
  const navigate = useNavigate();

  /** The address with some filters changed, or taken away with null. The others stay. */
  const pathWith = (changes: Changes): string => {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value);
      else next.delete(name);
    }
    return `?${next.toString()}`;
  };
  return {
    pathWith,
    change: (changes: Changes) => void navigate(pathWith(changes), { preventScrollReset: true }),
    /** One of the values given, or null for anything else. */
    oneOf: <T extends string>(name: string, values: readonly T[]): T | null =>
      values.find((value) => value === params.get(name)) ?? null,
    id: (name: string): string | null => {
      const value = params.get(name);
      return value && isUuid(value) ? value : null;
    },
    text: (name: string): string | null => params.get(name)?.trim().slice(0, 100) || null,
  };
}
