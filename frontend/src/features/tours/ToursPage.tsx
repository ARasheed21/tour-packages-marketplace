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

import { destinationsQuery, type SentenceAnswer, tourFeaturesQuery, tourSearchQuery } from "./api";
import { ActiveFilters } from "./components/ActiveFilters";
import { FilterPanel } from "./components/FilterPanel";
import { SearchNotice } from "./components/SearchNotice";
import { TourCard, TourCardSkeleton } from "./components/TourCard";
import { featureName } from "./features";
import {
  activeFilterCount,
  isFiltered,
  isSentence,
  MAX_SENTENCE_LENGTH,
  NO_FILTERS,
  readFilters,
  SENTENCE_EXAMPLE,
  type Sort,
  sortFound,
  sortsFor,
  type TourFilters,
  withUnderstood,
  writeFilters,
} from "./search";

type Change = (patch: Partial<TourFilters>) => void;

export function ToursPage() {
  const [params, setParams] = useSearchParams();
  const address = readFilters(params);
  const destinations = useQuery(destinationsQuery);
  const search = useTourSearch(address);

  // Once a sentence is understood, its filters are shown, and changing one of them goes on from
  // there: the address then has the words and filters that are left, and nothing is read again.
  const { answer } = search;
  const filters =
    address.ask !== null && answer ? withUnderstood(address, answer.understood) : address;
  const go = (next: TourFilters) => setParams(writeFilters(next), { preventScrollReset: true });
  const change: Change = (patch) => go({ ...filters, ...patch });

  const onSearch = (text: string | null) => {
    if (text === typedIn(address)) return;
    if (text === null) go({ ...address, ask: null, q: null, words: address.words && "" });
    // The filters beside words are those of an older sentence. A new one starts afresh, but keeps
    // what somebody chose before typing.
    else
      go({ ...(address.words === null ? address : NO_FILTERS), q: null, ask: text, sort: "best" });
  };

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
        <SearchText value={typedIn(address)} onSearch={onSearch} />
        <PhoneFilters filters={filters} onChange={change} />
        <Select
          aria-label="Sort by"
          className="flex-1 sm:w-48 sm:flex-none"
          value={address.sort}
          onChange={(event) => go({ ...address, sort: event.target.value as Sort })}
        >
          {sortsFor(address).map(({ value, label }) => (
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
            search={search}
            address={address}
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

/** What the search box shows for an address. */
function typedIn({ ask, words, q }: TourFilters): string | null {
  return (ask ?? words ?? q) || null;
}

function SearchText({
  value,
  onSearch,
}: {
  value: string | null;
  onSearch: (text: string | null) => void;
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
        aria-label="What are you looking for?"
        placeholder={SENTENCE_EXAMPLE}
        dir="auto"
        className="border-input bg-surface"
        maxLength={MAX_SENTENCE_LENGTH}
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

/** The API gives no more than this for a sentence. */
const MOST_FOUND = 50;

function countLabel(count: number, more: boolean, answer: SentenceAnswer | null): string {
  const full = answer !== null && count >= MOST_FOUND;
  if (full && answer.understood.words) return `The ${count} best matches`;
  // Nothing but filters: these are the newest ones that fit, and none is a better match.
  if (more || full) return `Showing the first ${count} tours`;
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
  notice,
  hidden = false,
  busy = false,
  children,
}: {
  text: string;
  notice?: ReactNode;
  /** For when the content says the same to those who see it. */
  hidden?: boolean;
  busy?: boolean;
  children: ReactNode;
}) {
  return (
    <div aria-busy={busy}>
      <div role="status">
        <p className={cn(hidden ? "sr-only" : "mb-4 text-sm text-muted-foreground")}>{text}</p>
        {notice}
      </div>
      {children}
    </div>
  );
}

function resultSize(count: number): "0" | "1-5" | "6+" {
  if (count === 0) return "0";
  return count <= 5 ? "1-5" : "6+";
}

type TourSearch = ReturnType<typeof useTourSearch>;

function useTourSearch(address: TourFilters) {
  const query = useInfiniteQuery({
    ...tourSearchQuery(address),
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
  });
  const [first] = query.data?.pages ?? [];
  // What was understood of the sentence before says nothing about this one.
  return { query, answer: (!query.isPlaceholderData && first?.answer) || null };
}

function Results({
  search: { query: search, answer },
  address,
  filters,
  onShowAll,
}: {
  search: TourSearch;
  address: TourFilters;
  /** Those of the address, or what its sentence was understood as. */
  filters: TourFilters;
  onShowAll: () => void;
}) {
  const found = search.data?.pages.flatMap((page) => page.items) ?? [];
  const sentence = isSentence(address);
  const [firstPage] = search.data?.pages ?? [];
  // Also the old ones, so that they don't change places while the next search is on its way.
  const tours = firstPage?.answer ? sortFound(found, address.sort) : found;
  const { data: features } = useQuery(tourFeaturesQuery);

  // Another order of what a sentence found is not another search.
  const searched = sentence ? { ...address, sort: NO_FILTERS.sort } : address;
  const { sort } = address;
  useSeen(
    firstPage && !search.isPlaceholderData ? writeFilters(searched).toString() : null,
    () => ({
      name: "tours_searched",
      props: {
        destination: filters.destination ?? undefined,
        category: filters.category ?? undefined,
        sort: sort === "best" ? undefined : sort,
        has_words: typedIn(address) !== null,
        by_sentence: sentence || undefined,
        min_price: filters.minPrice ?? undefined,
        max_price: filters.maxPrice ?? undefined,
        results: resultSize(answer?.closestOnly ? 0 : (firstPage?.items.length ?? 0)),
      },
    }),
  );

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
      <Announced text={sentence ? "Searching" : "Loading tours"} hidden={!sentence}>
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
  const notice = answer ? <SearchNotice answer={answer} found={tours.length} /> : null;
  if (tours.length === 0 && !search.isPlaceholderData) {
    return sentence || filters.q || isFiltered(filters) ? (
      <Announced text={NOTHING_MATCHES} notice={notice} hidden>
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
      text={
        search.isPlaceholderData
          ? "Searching"
          : countLabel(tours.length, search.hasNextPage, answer)
      }
      notice={notice}
      busy={search.isPlaceholderData}
    >
      <ul
        ref={list}
        className={cn(GRID, "transition-opacity", search.isPlaceholderData && "opacity-50")}
      >
        {tours.map((tour) => (
          <li key={tour.id}>
            <TourCard
              tour={tour}
              month={filters.month}
              notConfirmed={tour.not_confirmed?.map((key) => featureName(features, key))}
              heading="h2"
            />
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
