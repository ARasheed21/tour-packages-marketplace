import type { InfiniteData, UseInfiniteQueryResult } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef } from "react";

import { cn } from "@/lib/cn";

import { Button } from "./button";
import { type Columns, ListHead } from "./list-panel";
import { LoadError, Skeleton } from "./states";

/** A list that grows with "Load more", and what stands there while it loads, fails or is empty. */
export function InfiniteList<T extends { id: string }>({
  query,
  what,
  empty,
  rows = false,
  columns,
  children,
}: {
  query: UseInfiniteQueryResult<InfiniteData<{ items: T[] }>>;
  /** What is listed, such as "bookings". */
  what: string;
  empty: ReactNode;
  /** Lines in a `ListPanel` instead of cards. */
  rows?: boolean;
  /** Lines with the names of the columns above them. */
  columns?: Columns;
  children: (item: T) => ReactNode;
}) {
  const lines = rows || columns !== undefined;
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];

  // After "Load more" the button moves or disappears. The keyboard carries on at the new items.
  const list = useRef<HTMLUListElement>(null);
  const focusAt = useRef<number | null>(null);
  useEffect(() => {
    if (focusAt.current === null || items.length <= focusAt.current) return;
    const row = list.current?.children[focusAt.current];
    const target = row?.querySelector("a, button") ?? row;
    if (target instanceof HTMLElement) target.focus();
    focusAt.current = null;
  }, [items.length]);

  if (query.isPending) {
    return (
      <div role="status" className={cn("grid gap-4", lines && "gap-3 p-4 sm:p-5")}>
        <span className="sr-only">Loading the {what}</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className={lines ? "h-14" : "h-32 rounded-card"} />
        ))}
      </div>
    );
  }
  if (query.isError && items.length === 0) {
    return (
      <LoadError
        className={lines ? "m-4 sm:m-5" : undefined}
        title={`The ${what} didn't load`}
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (items.length === 0 && !query.isPlaceholderData) return empty;
  return (
    <div aria-busy={query.isPlaceholderData} className={lines ? "@container" : undefined}>
      {columns ? <ListHead columns={columns} /> : null}
      <ul
        ref={list}
        className={cn(
          "transition-opacity",
          lines ? "divide-y divide-border" : "grid gap-4",
          query.isPlaceholderData && "opacity-50",
        )}
      >
        {items.map((item) => (
          <li
            key={item.id}
            tabIndex={-1}
            className={cn(
              "min-w-0 focus:outline-none",
              // The rows have a ground of their own when they are pointed at.
              lines && "overflow-hidden last:rounded-b-card",
            )}
          >
            {children(item)}
          </li>
        ))}
      </ul>
      {query.isFetchNextPageError ? (
        <LoadError
          className={lines ? "m-4 sm:m-5" : "mt-6"}
          title={`The next ${what} didn't load`}
          error={query.error}
          retrying={query.isFetchingNextPage}
          onRetry={() => void query.fetchNextPage()}
        />
      ) : query.hasNextPage ? (
        <div className={cn("flex justify-center", lines ? "border-t border-border p-4" : "mt-8")}>
          <Button
            variant="outline"
            loading={query.isFetchingNextPage}
            onClick={() => {
              focusAt.current = items.length;
              void query.fetchNextPage();
            }}
          >
            Load more {what}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
