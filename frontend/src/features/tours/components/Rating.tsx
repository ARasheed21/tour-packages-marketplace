import { Star } from "lucide-react";

import { cn } from "@/lib/cn";

function reviews(count: number): string {
  return count === 1 ? "1 review" : `${count} reviews`;
}

/** "★ 4.8 (12)", read out as "Rated 4.8 out of 5, 12 reviews". */
export function Rating({
  average,
  count,
  className,
}: {
  average: string;
  count: number;
  className?: string;
}) {
  if (count === 0) {
    return <span className={cn("text-sm text-muted-foreground", className)}>No rating yet</span>;
  }
  const value = Number(average).toFixed(1);
  return (
    <span className={cn("inline-flex items-center gap-1 text-sm", className)}>
      <Star className="size-4 fill-star text-star" aria-hidden />
      <span aria-hidden>
        <span className="font-semibold">{value}</span> ({count})
      </span>
      <span className="sr-only">
        Rated {value} out of 5, {reviews(count)}
      </span>
    </span>
  );
}

/** On the photo of a tour that nobody has reviewed yet: it is new, not badly rated. */
export function NewBadge({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "rounded-full bg-primary px-3 py-1 text-caption font-semibold text-accent ring-1 ring-white/30",
        className,
      )}
    >
      New<span className="sr-only">, no reviews yet</span>
    </span>
  );
}

/** The stars of one review. */
export function Stars({ rating }: { rating: number }) {
  return (
    <span className="inline-flex gap-0.5">
      <span className="sr-only">{rating} out of 5 stars</span>
      {[1, 2, 3, 4, 5].map((star) => (
        <Star
          key={star}
          aria-hidden
          className={cn("size-4", star <= rating ? "fill-star text-star" : "text-input")}
        />
      ))}
    </span>
  );
}
