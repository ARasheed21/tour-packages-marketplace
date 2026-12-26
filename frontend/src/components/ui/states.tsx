import type { ReactNode } from "react";

import { errorMessage } from "@/api/errors";
import { cn } from "@/lib/cn";

import { Button } from "./button";
import { Card } from "./card";

/** Says what is missing and what to do next, where a list would otherwise be blank. */
export function EmptyState({
  icon,
  title,
  children,
  action,
}: {
  icon: ReactNode;
  title: string;
  children: ReactNode;
  action?: ReactNode;
}) {
  return (
    <Card data-empty className="flex flex-col items-center px-6 py-12 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-primary-soft text-primary [&_svg]:size-6">
        {icon}
      </span>
      <h2 className="mt-4 text-lg font-semibold">{title}</h2>
      <p className="mt-1 max-w-md text-sm text-muted-foreground">{children}</p>
      {action ? <div className="mt-5">{action}</div> : null}
    </Card>
  );
}

/** For content that didn't load. The rest of the page stays usable. */
export function LoadError({
  title,
  error,
  onRetry,
  retrying = false,
  className,
}: {
  title: string;
  error: unknown;
  onRetry: () => void;
  retrying?: boolean;
  className?: string;
}) {
  return (
    <div
      role="alert"
      className={cn(
        "flex flex-col items-start gap-3 rounded-card border border-danger/30 bg-danger-soft p-5 text-sm",
        className,
      )}
    >
      <div>
        <p className="font-semibold">{title}</p>
        <p className="mt-0.5">{errorMessage(error)}</p>
      </div>
      <Button size="sm" variant="outline" onClick={onRetry} loading={retrying}>
        Try again
      </Button>
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded-control bg-border", className)} />;
}
