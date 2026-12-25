import * as Dialog from "@radix-ui/react-dialog";
import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Compass, Search, SearchX, SlidersHorizontal, X } from "lucide-react";
import { type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import { useSeen } from "@/analytics/AnalyticsContext";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { EmptyState, LoadError } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import { slugLabel } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { destinationsQuery, tourSearchQuery } from "./api";
import { ActiveFilters } from "./components/ActiveFilters";
import { FilterPanel } from "./components/FilterPanel";
import { TourCard, TourCardSkeleton } from "./components/TourCard";
import {
  activeFilterCount,
  MAX_QUERY_LENGTH,
  NO_FILTERS,
  readFilters,
  SORTS,
  type TourFilters,
  type TourSort,
  writeFilters,
} from "./search";

type Change = (patch: Partial<TourFilters>) => void;

export function ToursPage() {
  const [params, setParams] = useSearchParams();
  const filters = readFilters(params);
  const destinations = useQuery(destinationsQuery);

  const change: Change = (patch) =>
    setParams(writeFilters({ ...filters, ...patch }), { preventScrollReset: true });

  const place = filters.destination
    ? (destinations.data?.find(({ slug }) => slug === filters.destination)?.name ??
      slugLabel(filters.destination))
    : null;
  const title = place ? `Tours in ${place}` : "Tours";
  useDocumentTitle(title);

  const heading = useRef<HTMLHeadingElement>(null);
  const focusHeading = useCallback(() => heading.current?.focus({ preventScroll: true }), []);

  return (
    <div data-paper className="mx-auto max-w-page px-4 py-8 sm:px-6 sm:py-10">
      <h1
        ref={heading}
        tabIndex={-1}
        className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-[1.3] font-bold focus:outline-none"
      >
        {title}
      </h1>

      <div className="mt-5 flex flex-wrap gap-3">
        <SearchText value={filters.q} onSearch={(q) => change({ q })} />
        <PhoneFilters filters={filters} onChange={change} />
        <Select
          aria-label="Sort by"
          className="flex-1 sm:w-48 sm:flex-none"
          value={filters.sort}
          onChange={(event) => change({ sort: event.target.value as TourSort })}
        >
          {SORTS.map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </div>

      <div className="mt-6 grid items-start gap-6 lg:grid-cols-[17rem_1fr]">
        <aside className="hidden rounded-card border border-border bg-surface p-5 shadow-card lg:block">
          <FilterPanel filters={filters} onChange={change} />
        </aside>
        <div className="grid min-w-0 gap-5">
          <ActiveFilters filters={filters} onChange={change} onEmptied={focusHeading} />
          <Results
            filters={filters}
            onShowAll={() => {
              change(NO_FILTERS);
              focusHeading();
            }}
          />
        </div>
      </div>
    </div>
  );
}

function SearchText({
  value,
  onSearch,
}: {
  value: string | null;
  onSearch: (q: string | null) => void;
}) {
  const [shown, setShown] = useState(value);
  const [text, setText] = useState(value ?? "");
  // The address changed elsewhere: a removed chip, the back button.
  if (shown !== value) {
    setShown(value);
    setText(value ?? "");
  }
  return (
    <form
      role="search"
      className="flex min-w-0 basis-full gap-2 md:flex-1 md:basis-0"
      onSubmit={(event) => {
        event.preventDefault();
        onSearch(text.trim() || null);
      }}
    >
      <Input
        type="search"
        aria-label="Place or tour"
        placeholder="Search a place or a tour"
        className="border-input bg-surface"
        maxLength={MAX_QUERY_LENGTH}
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <Button type="submit" className="h-12" aria-label="Search">
        <Search aria-hidden />
      </Button>
    </form>
  );
}

/** Below the desktop width the filters sit in a panel from the bottom of the screen. */
function PhoneFilters({ filters, onChange }: { filters: TourFilters; onChange: Change }) {
  const count = activeFilterCount(filters);
  const [open, setOpen] = useState(false);
  const priceFormId = useId();
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <Button variant="outline" className="h-12 flex-1 bg-surface sm:flex-none lg:hidden">
          <SlidersHorizontal aria-hidden />
          {count ? `Filters (${count})` : "Filters"}
        </Button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-[rgb(0_20_40/0.55)] backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-x-0 bottom-0 z-50 mx-auto flex max-h-[90dvh] max-w-lg flex-col rounded-t-panel bg-surface shadow-overlay focus:outline-none"
        >
          <div className="flex items-center justify-between border-b border-border px-5 py-4">
            <Dialog.Title className="text-lg font-semibold">Filters</Dialog.Title>
            <Dialog.Close
              aria-label="Close filters"
              className="grid size-10 place-items-center rounded-full text-primary hover:bg-primary-soft focus-visible:outline-2"
            >
              <X className="size-5" aria-hidden />
            </Dialog.Close>
          </div>
          <div className="overflow-y-auto p-5">
            <FilterPanel
              filters={filters}
              onChange={onChange}
              priceFormId={priceFormId}
              onApplied={() => setOpen(false)}
            />
          </div>
          <div className="border-t border-border p-4">
            {/* Sends the price form, so a wrong price keeps the panel open with its message. */}
            <Button type="submit" form={priceFormId} className="w-full">
              Show tours
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

const GRID = "grid gap-x-6 gap-y-8 sm:grid-cols-2 xl:grid-cols-3";

function countLabel(count: number, more: boolean): string {
  if (more) return `Showing the first ${count} tours`;
  return count === 1 ? "1 tour" : `${count} tours`;
}

const NOTHING_MATCHES = "No tours match your search";
const NO_TOURS_YET = "The first tours are on their way";

/**
 * The results below one line that says what they are. Screen readers read a status only when its
 * text changes, so it has to be the same element whatever is found.
 */
function Announced({
  text,
  hidden = false,
  busy = false,
  children,
}: {
  text: string;
  /** For when the content says the same to those who see it. */
  hidden?: boolean;
  busy?: boolean;
  children: ReactNode;
}) {
  return (
    <div aria-busy={busy}>
      <p role="status" className={cn(hidden ? "sr-only" : "mb-4 text-sm text-muted-foreground")}>
        {text}
      </p>
      {children}
    </div>
  );
}

function resultSize(count: number): "0" | "1-5" | "6+" {
  if (count === 0) return "0";
  return count <= 5 ? "1-5" : "6+";
}

function Results({ filters, onShowAll }: { filters: TourFilters; onShowAll: () => void }) {
  const search = useInfiniteQuery({
    ...tourSearchQuery(filters),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const tours = search.data?.pages.flatMap((page) => page.items) ?? [];

  const [firstPage] = search.data?.pages ?? [];
  useSeen(firstPage && !search.isPlaceholderData ? writeFilters(filters).toString() : null, () => ({
    name: "tours_searched",
    props: {
      destination: filters.destination ?? undefined,
      category: filters.category ?? undefined,
      sort: filters.sort,
      has_words: filters.q !== null,
      min_price: filters.minPrice ?? undefined,
      max_price: filters.maxPrice ?? undefined,
      results: resultSize(firstPage?.items.length ?? 0),
    },
  }));

  // After "Load more" the button moves or disappears. The keyboard carries on at the new tours.
  const list = useRef<HTMLUListElement>(null);
  const focusAt = useRef<number | null>(null);
  useEffect(() => {
    if (focusAt.current === null || tours.length <= focusAt.current) return;
    list.current?.children[focusAt.current]?.querySelector("a")?.focus();
    focusAt.current = null;
  }, [tours.length]);

  if (search.isPending) {
    return (
      <Announced text="Loading tours" hidden>
        <div className={GRID}>
          {[0, 1, 2, 3, 4, 5].map((i) => (
            <TourCardSkeleton key={i} />
          ))}
        </div>
      </Announced>
    );
  }
  if (search.isError && tours.length === 0) {
    return (
      <LoadError
        title="The tours didn't load"
        error={search.error}
        retrying={search.isFetching}
        onRetry={() => void search.refetch()}
      />
    );
  }
  if (tours.length === 0 && !search.isPlaceholderData) {
    return filters.q || activeFilterCount(filters) ? (
      <Announced text={NOTHING_MATCHES} hidden>
        <EmptyState
          icon={<SearchX aria-hidden />}
          title={NOTHING_MATCHES}
          action={<Button onClick={onShowAll}>Show all tours</Button>}
        >
          Try another place or month, a wider price range or fewer filters.
        </EmptyState>
      </Announced>
    ) : (
      <Announced text={NO_TOURS_YET} hidden>
        {" "}
        <EmptyState icon={<Compass aria-hidden />} title={NO_TOURS_YET}>
          Our providers are preparing their packages. Come back soon to see them here.
        </EmptyState>
      </Announced>
    );
  }

  return (
    <Announced
      text={search.isPlaceholderData ? "Searching" : countLabel(tours.length, search.hasNextPage)}
      busy={search.isPlaceholderData}
    >
      <ul
        ref={list}
        className={cn(GRID, "transition-opacity", search.isPlaceholderData && "opacity-50")}
      >
        {tours.map((tour) => (
          <li key={tour.id}>
            <TourCard tour={tour} month={filters.month} heading="h2" />
          </li>
        ))}
      </ul>
      {search.isFetchNextPageError ? (
        <LoadError
          className="mt-6"
          title="The next tours didn't load"
          error={search.error}
          retrying={search.isFetchingNextPage}
          onRetry={() => void search.fetchNextPage()}
        />
      ) : search.hasNextPage ? (
        <div className="mt-8 flex justify-center">
          <Button
            variant="outline"
            loading={search.isFetchingNextPage}
            onClick={() => {
              focusAt.current = tours.length;
              void search.fetchNextPage();
            }}
          >
            Load more tours
          </Button>
        </div>
      ) : null}
    </Announced>
  );
}
