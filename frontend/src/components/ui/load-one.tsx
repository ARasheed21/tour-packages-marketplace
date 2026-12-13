import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { ApiError } from "@/api/errors";

import { LoadError, Skeleton } from "./states";

/** One thing named in the address, and what stands there while it loads, fails or is not found. */
export function LoadOne<T>({
  query,
  what,
  gone,
  children,
}: {
  query: UseQueryResult<T>;
  /** Such as "booking". */
  what: string;
  /** Somebody else's thing looks the same as one that never existed. */
  gone: ReactNode;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) {
    return (
      <div role="status">
        <span className="sr-only">Loading your {what}</span>
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="mt-6 h-32 rounded-card" />
        <Skeleton className="mt-6 h-64 rounded-card" />
      </div>
    );
  }
  if (query.error instanceof ApiError && query.error.status === 404) return gone;
  // What is already on screen stays there when asking for news fails.
  if (query.isLoadingError) {
    return (
      <LoadError
        title={`Your ${what} didn't load`}
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  return children(query.data);
}
