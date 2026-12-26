import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

/** The numbers on top of a dashboard, in one box. Each leads to what it counts. */
export function StatTiles({ label, children }: { label: string; children: ReactNode }) {
  return (
    // The lines between the tiles are the ground showing through the gaps.
    <ul
      aria-label={label}
      className="grid grid-cols-2 gap-px overflow-hidden rounded-card border border-border bg-border shadow-card xl:grid-cols-4"
    >
      {children}
    </ul>
  );
}

export function StatTile({
  Icon,
  name,
  value,
  failed = false,
  note,
  to,
}: {
  Icon: LucideIcon;
  name: string;
  /** Not there yet while it loads. */
  value: ReactNode;
  failed?: boolean;
  note: string;
  to: string;
}) {
  return (
    <li className="min-w-0 bg-surface">
      <Link
        to={to}
        className="block h-full px-4 py-4 transition-colors hover:bg-surface-muted focus-visible:outline-2 focus-visible:-outline-offset-2 sm:px-5"
      >
        <span className="flex items-center gap-2 text-sm text-muted-foreground">
          <Icon className="size-4 shrink-0 max-sm:hidden" aria-hidden />
          {name}
        </span>{" "}
        <span className="mt-0.5 block text-xl leading-tight font-bold wrap-anywhere text-primary sm:text-2xl">
          {value ?? <span aria-hidden>{failed ? "–" : "\u00a0"}</span>}
        </span>{" "}
        <span className="mt-0.5 block text-xs text-muted-foreground">
          {failed ? "Didn't load" : value === undefined ? "Loading" : note}
        </span>
      </Link>
    </li>
  );
}
