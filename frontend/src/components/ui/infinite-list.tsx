import type { InfiniteData, UseInfiniteQueryResult } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef } from "react";

import { cn } from "@/lib/cn";

import { Button } from "./button";
import { LoadError, Skeleton } from "./states";

/** A list that grows with "Load more", and what stands there while it loads, fails or is empty. */
export function InfiniteList<T extends { id: string }>({
  query,
  what,
  empty,
  children,
}: {
  query: UseInfiniteQueryResult<InfiniteData<{ items: T[] }>>;
  /** What is listed, such as "bookings". */
  what: string;
  empty: ReactNode;
  children: (item: T) => ReactNode;
}) {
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
      <div role="status" className="grid gap-4">
        <span className="sr-only">Loading the {what}</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-32 rounded-card" />
        ))}
      </div>
    );
  }
  if (query.isError && items.length === 0) {
    return (
      <LoadError
        title={`The ${what} didn't load`}
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (items.length === 0 && !query.isPlaceholderData) return empty;
  return (
    <div aria-busy={query.isPlaceholderData}>
      <ul
        ref={list}
        className={cn("grid gap-4 transition-opacity", query.isPlaceholderData && "opacity-50")}
      >
        {items.map((item) => (
          <li key={item.id} tabIndex={-1} className="min-w-0 focus:outline-none">
            {children(item)}
          </li>
        ))}
      </ul>
      {query.isFetchNextPageError ? (
        <LoadError
          className="mt-6"
          title={`The next ${what} didn't load`}
          error={query.error}
          retrying={query.isFetchingNextPage}
          onRetry={() => void query.fetchNextPage()}
        />
      ) : query.hasNextPage ? (
        <div className="mt-8 flex justify-center">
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
