import type { ReactNode } from "react";

/** The heading strip and width shared by signed-in pages. */
export function DashboardShell({
  title,
  description,
  action,
  children,
}: {
  title: string;
  description?: string;
  /** The main button of the page, next to the title. */
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-page px-4 py-8 sm:px-6 sm:py-10">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-4">
        <div className="min-w-0">
          <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-[1.3] font-bold">{title}</h1>
          {description ? (
            <p className="mt-1 wrap-anywhere text-muted-foreground">{description}</p>
          ) : null}
        </div>
        {action}
      </div>
      <div className="mt-6">{children}</div>
    </div>
  );
}
