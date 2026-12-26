import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";

import { tourFeaturesQuery } from "../api";
import { featureName } from "../features";

/** The features that the provider confirmed. */
export function Features({ keys }: { keys: readonly string[] }) {
  const { data: list, isPending } = useQuery(tourFeaturesQuery);
  return (
    <ul className="grid gap-x-6 gap-y-2 sm:grid-cols-2" aria-busy={isPending}>
      {keys.map((key) => (
        <li key={key} className="flex gap-2.5">
          <Check className="mt-1 size-4 shrink-0 text-success" strokeWidth={2.5} aria-hidden />
          <span className="min-w-0 wrap-anywhere">{featureName(list, key)}</span>
        </li>
      ))}
    </ul>
  );
}
