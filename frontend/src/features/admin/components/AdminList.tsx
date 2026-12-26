import type { InfiniteData, UseInfiniteQueryResult } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { InfiniteList } from "@/components/ui/infinite-list";
import type { Columns } from "@/components/ui/list-panel";
import { EmptyState } from "@/components/ui/states";

import type { AdminPage } from "../api";

/** Inside a `ListPanel`: how many there are, the list itself, and the way out of filters that match nothing. */
export function AdminList<T extends { id: string }>({
  query,
  what: [one, many],
  narrowed,
  all,
  none,
  ref,
  columns,
  children,
}: {
  query: UseInfiniteQueryResult<InfiniteData<AdminPage<T>>>;
  /** Such as ["provider", "providers"]. */
  what: readonly [string, string];
  /** Whether filters are in use. */
  narrowed: boolean;
  /** The address of the whole list. */
  all: string;
  /** Said when there is nothing at all yet. */
  none: string;
  /** The line with the number takes the keyboard focus after a decision in a row. */
  ref?: Ref<HTMLParagraphElement>;
  /** Without them the rows are stacked. */
  columns?: Columns;
  children: (item: T) => ReactNode;
}) {
  const total = query.data?.pages.at(-1)?.page.total;
  return (
    <>
      {total === undefined ? null : (
        <p
          ref={ref}
          tabIndex={-1}
          role="status"
          className="px-4 py-3 text-sm text-muted-foreground focus:outline-none sm:px-5"
        >
          {total.toLocaleString("en-US")} {total === 1 ? one : many}
        </p>
      )}
      <InfiniteList
        query={query}
        what={many}
        rows
        columns={columns}
        empty={
          narrowed ? (
            <EmptyState
              icon={<SearchX aria-hidden />}
              title={`No ${many} match`}
              action={
                <Button asChild variant="outline">
                  <Link to={all}>Show all {many}</Link>
                </Button>
              }
            >
              Try other filters, or look at the whole list.
            </EmptyState>
          ) : (
            <EmptyState icon={<SearchX aria-hidden />} title={`No ${many} yet`}>
              {none}
            </EmptyState>
          )
        }
      >
        {children}
      </InfiniteList>
    </>
  );
}
