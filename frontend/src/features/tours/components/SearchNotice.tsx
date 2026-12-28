import { Info } from "lucide-react";

import type { SentenceAnswer } from "../api";

/** What somebody should know about the tours that a sentence found. */
function noticesFor({ understood, closestOnly, found }: SentenceAnswer & { found: number }) {
  const unusedPrice = (["min_price", "max_price"] as const).some(
    (name) => understood.ignored.includes(name) && !understood[name],
  );
  return [
    closestOnly && found > 0 ? "No exact match. These are the closest tours." : null,
    unusedPrice ? "Prices are in US dollars, so we didn't use the price in your search." : null,
  ].filter((text) => text !== null);
}

/** Belongs in the status line of the results, so that screen readers say it too. */
export function SearchNotice({ answer, found }: { answer: SentenceAnswer; found: number }) {
  return noticesFor({ ...answer, found }).map((text) => (
    <p
      key={text}
      className="mb-3 flex items-start gap-2.5 rounded-card border border-primary/20 bg-primary-soft px-4 py-3 text-sm font-medium text-primary"
    >
      <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
      {text}
    </p>
  ));
}
