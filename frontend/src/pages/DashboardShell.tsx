import type { ReactNode } from "react";

/** The heading strip and width shared by signed-in pages. */
export function DashboardShell({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: ReactNode;
}) {
  return (
    <div className="mx-auto max-w-page px-4 py-8 sm:px-6 sm:py-10">
      <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-[1.3] font-bold">{title}</h1>
      {description ? <p className="mt-1 text-muted-foreground">{description}</p> : null}
      <div className="mt-6">{children}</div>
    </div>
  );
}
