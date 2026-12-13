import type { ReactNode } from "react";
import { Link } from "react-router";

/** One thing in a list. The title's link covers the whole card. */
export function RowCard({
  to,
  title,
  lead,
  badge,
  heading: Heading = "h2",
  children,
}: {
  to: string;
  title: string;
  /** Before the text, such as a photo. */
  lead?: ReactNode;
  badge: ReactNode;
  /** One level below the heading of the list. */
  heading?: "h2" | "h3";
  children: ReactNode;
}) {
  return (
    <article className="relative flex gap-4 rounded-card border border-border bg-surface p-4 shadow-card transition-shadow hover:shadow-raised sm:items-center">
      {lead}
      <div className="flex min-w-0 flex-1 flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 text-sm">
          <Heading className="mb-0.5 line-clamp-2 text-[1.0625rem] leading-snug font-semibold wrap-anywhere">
            <Link
              to={to}
              className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
            >
              {title}
            </Link>
          </Heading>
          {children}
        </div>
        <div className="flex shrink-0 flex-wrap items-center gap-2 sm:flex-col sm:items-end">
          {badge}
        </div>
      </div>
    </article>
  );
}
