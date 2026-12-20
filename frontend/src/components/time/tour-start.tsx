import { formatTourStart, formatYourTime } from "@/lib/format";

/**
 * When a tour starts, on the tour's own clock, with the visitor's clock underneath
 * when it reads differently.
 */
export function TourStart({ startsAt, timeZone }: { startsAt: string; timeZone: string }) {
  const yours = formatYourTime(startsAt, timeZone);
  return (
    <>
      <time dateTime={startsAt}>{formatTourStart(startsAt, timeZone)}</time>
      {yours ? <span className="block text-sm text-muted-foreground">{yours}</span> : null}
    </>
  );
}
