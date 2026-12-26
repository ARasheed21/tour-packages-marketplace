import { type ReactNode, useId } from "react";
import { Link } from "react-router";

/** A titled box whose rows reach its edges. For text and forms there is `Section`. */
export function Panel({
  title,
  action,
  children,
}: {
  title: string;
  /** Beside the title, such as a `PanelLink`. */
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className="min-w-0 rounded-card border border-border bg-surface shadow-card"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1 px-4 pt-4 pb-3 sm:px-5">
        <h2 id={id} className="text-base font-semibold wrap-anywhere">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function PanelLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link
      to={to}
      className="rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline"
    >
      {children}
    </Link>
  );
}

/** `ListRow`s in a panel. */
export function PanelRows({ children }: { children: ReactNode }) {
  return (
    <ul className="@container divide-y divide-border border-t border-border [&>li]:min-w-0 [&>li:last-child]:overflow-hidden [&>li:last-child]:rounded-b-card">
      {children}
    </ul>
  );
}
