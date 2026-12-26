import { cva } from "class-variance-authority";
import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { cn } from "@/lib/cn";

/** How the rows of a list become lines of a table once there is room. */
export interface Columns {
  /** Classes such as "@4xl:grid-cols-[2fr_1fr_1rem]". The last column holds the arrow. */
  grid: string;
  /** One name for each column but the last. */
  heads: readonly string[];
}

/** White ground for a list with its filters. An empty list needs no second box inside it. */
export function ListPanel({ children }: { children: ReactNode }) {
  return (
    <div className="overflow-clip rounded-card border border-border bg-surface shadow-card [&_[data-empty]]:border-0 [&_[data-empty]]:shadow-none">
      {children}
    </div>
  );
}

const LINE = "@4xl:grid @4xl:items-center @4xl:gap-x-4";

/** The names of the columns. The cells speak for themselves, so only sighted people need them. */
export function ListHead({ columns: { grid, heads } }: { columns: Columns }) {
  return (
    <div
      aria-hidden
      className={cn(
        "hidden border-y border-border bg-surface-muted px-5 py-2 text-xs font-medium text-muted-foreground first:border-t-0",
        LINE,
        grid,
      )}
    >
      {heads.map((head, index) => (
        <span key={index}>{head}</span>
      ))}
    </div>
  );
}

/** The link in a row's title covers the whole row. */
export const ROW_LINK =
  "text-left after:absolute after:inset-0 focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-ring";

/**
 * One thing in a list: stacked where it is narrow, a line of the table where it is wide. The
 * `Cell`s follow the order of the columns.
 */
export function ListRow({
  columns,
  to,
  title,
  lead,
  end,
  heading: Heading = "h2",
  children,
}: {
  /** Without columns a row is always stacked, such as on a dashboard. */
  columns?: Columns;
  to: string;
  title: string;
  /** In a column of its own before the title, such as a photo. */
  lead?: ReactNode;
  /** The last column, such as the state. */
  end: ReactNode;
  /** One level below the heading of the list. */
  heading?: "h2" | "h3";
  children?: ReactNode;
}) {
  const wide = columns !== undefined;
  return (
    <article
      className={cn(
        "relative flex items-start gap-3.5 px-4 py-3.5 text-sm transition-colors hover:bg-surface-muted sm:px-5",
        wide && ["@4xl:py-2.5", LINE, columns.grid],
      )}
    >
      {lead}
      <div
        className={cn(
          "flex min-w-0 flex-1 flex-col gap-2 self-center @lg:flex-row @lg:items-center @lg:justify-between @lg:gap-4",
          wide && "@4xl:contents",
        )}
      >
        <div className={cn("grid min-w-0 gap-0.5", wide && "@4xl:contents")}>
          <Heading className="line-clamp-2 text-[0.9375rem] leading-snug font-semibold wrap-anywhere">
            <Link to={to} className={ROW_LINK}>
              {title}
            </Link>
          </Heading>
          {children}
        </div>
        {/* Never so wide that no room is left for the title. */}
        <div
          className={cn(
            "flex min-w-0 shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5 @lg:max-w-[45%] @lg:justify-end",
            wide && "@4xl:max-w-none @4xl:justify-start",
          )}
        >
          {end}
        </div>
      </div>
      {wide ? (
        <ChevronRight className="hidden size-4 text-muted-foreground @4xl:block" aria-hidden />
      ) : null}
    </article>
  );
}

const cell = cva("min-w-0 wrap-anywhere", {
  variants: {
    tone: { plain: "", muted: "text-muted-foreground", strong: "font-semibold" },
    /** A remark that takes a line of its own under the others. */
    wide: { true: "@4xl:order-last @4xl:col-span-full" },
  },
  defaultVariants: { tone: "plain" },
});

/** An empty cell keeps its place in the table, and takes none in a stacked row. */
export function Cell({
  tone,
  wide = false,
  className,
  children,
}: {
  tone?: "plain" | "muted" | "strong";
  wide?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const empty = children === null || children === undefined || children === "";
  if (empty && wide) return null;
  return (
    <p className={cn(cell({ tone, wide }), empty && "hidden @4xl:block", className)}>{children}</p>
  );
}

/** Short cells that share a line while the row is stacked. */
export function CellGroup({ children }: { children: ReactNode }) {
  return <div className="flex flex-wrap gap-x-3 gap-y-0.5 @4xl:contents">{children}</div>;
}
