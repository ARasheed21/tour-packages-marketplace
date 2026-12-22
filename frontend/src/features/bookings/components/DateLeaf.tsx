import { cn } from "@/lib/cn";
import { dateParts, formatDate } from "@/lib/format";

/** The tour date as a leaf of a tear-off calendar. Faded when the trip is off. */
export function DateLeaf({ date, faded = false }: { date: string; faded?: boolean }) {
  const { month, day, year } = dateParts(date);
  return (
    <div
      className={cn(
        "w-16 shrink-0 self-start overflow-hidden rounded-button border border-border-strong bg-surface text-center shadow-card",
        faded && "shadow-none grayscale",
      )}
    >
      <time dateTime={date} className="sr-only">
        {formatDate(date)}
      </time>
      <div aria-hidden>
        <p className="bg-primary py-0.5 text-xs font-semibold text-accent">{month}</p>
        <p className="pt-1.5 text-2xl leading-none font-bold text-primary">{day}</p>
        <p className="pt-0.5 pb-1.5 text-xs text-muted-foreground">{year}</p>
      </div>
    </div>
  );
}
