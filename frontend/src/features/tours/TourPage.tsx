import { useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, Clock, MapPin, Shapes, ShieldCheck, Users, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";

import { useSeen } from "@/analytics/AnalyticsContext";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { LoadError, Skeleton } from "@/components/ui/states";
import { CancellationBar } from "@/features/cancellation/CancellationBar";
import { cn } from "@/lib/cn";
import { countryName, formatDays } from "@/lib/format";
import { initials } from "@/lib/initials";
import { SAME_PAGE } from "@/lib/same-page";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type Tour, tourDatesQuery, tourQuery } from "./api";
import { ApprovedProvider } from "./components/ApprovedProvider";
import { BookingBar } from "./components/BookingBar";
import { BookingCard } from "./components/BookingCard";
import { Features } from "./components/Features";
import { Gallery } from "./components/Gallery";
import { MoreTours } from "./components/MoreTours";
import { Rating } from "./components/Rating";
import { TourGone } from "./components/TourGone";
import { TourReviews } from "./components/TourReviews";
import { tourPath, toursPath } from "./paths";
import { listedPrice } from "./price";
import { useCanBook } from "./use-can-book";
import { useChosenDate } from "./use-chosen-date";

/* Phones read title, dates, text. On wide screens the dates stay in view on the right. */
const COLUMNS =
  "mt-6 grid items-start gap-x-14 gap-y-8 lg:mt-9 lg:grid-cols-[minmax(0,1fr)_24rem] lg:grid-rows-[auto_1fr] lg:gap-y-10";

export function TourPage() {
  const { tourId = "" } = useParams();
  // The API answers 422 to an id that can't be one. For a visitor it is simply not there.
  return isUuid(tourId) ? <LoadedTour key={tourId} tourId={tourId} /> : <TourGone />;
}

function LoadedTour({ tourId }: { tourId: string }) {
  const tour = useQuery(tourQuery(tourId));
  useQuery(tourDatesQuery(tourId)); // asked for now, so that the dates arrive with the tour

  if (tour.isPending) return <TourSkeleton />;
  if (tour.error instanceof ApiError && tour.error.status === 404) return <TourGone />;
  // A tour that is already on screen stays there when asking for news fails.
  if (tour.isLoadingError) {
    return (
      <div data-paper className="mx-auto max-w-page px-4 py-10 sm:px-6">
        <LoadError
          title="This tour didn't load"
          error={tour.error}
          retrying={tour.isFetching}
          onRetry={() => void tour.refetch()}
        />
      </div>
    );
  }
  return <TourDetails tour={tour.data} />;
}

/** The shape of the page, and longer than the screen, so that nothing jumps when it arrives. */
function TourSkeleton() {
  return (
    <div role="status" data-paper className="mx-auto min-h-dvh max-w-page px-4 pt-3 pb-10 sm:px-6">
      <span className="sr-only">Loading the tour</span>
      <Skeleton className="my-2 h-7 w-24" />
      <Skeleton className="-mx-4 mt-3 h-75 rounded-none sm:mx-0 sm:h-96 sm:rounded-panel lg:h-[29.5rem]" />
      <div className={COLUMNS}>
        <div className="grid gap-4">
          <Skeleton className="h-11 w-4/5" />
          <Skeleton className="h-6 w-1/2" />
          <Skeleton className="mt-2 h-24" />
        </div>
        <Skeleton className="h-96 rounded-panel lg:col-start-2 lg:row-span-2 lg:row-start-1" />
        <div className="grid gap-4 lg:col-start-1">
          <Skeleton className="h-7 w-1/3" />
          <Skeleton className="h-40" />
        </div>
      </div>
    </div>
  );
}

/** Keeps the readable part of the address right after a provider renames a tour. */
function useCorrectAddress(tour: Tour) {
  const { slug } = useParams();
  const navigate = useNavigate();
  const { search, hash } = useLocation();
  const path = tourPath(tour);
  useEffect(() => {
    if (slug !== tour.slug) {
      void navigate(
        { pathname: path, search, hash },
        { replace: true, preventScrollReset: true, state: SAME_PAGE },
      );
    }
  }, [navigate, path, slug, tour.slug, search, hash]);
}

function TourDetails({ tour }: { tour: Tour }) {
  useDocumentTitle(tour.title);
  useCorrectAddress(tour);
  const { data: dates } = useQuery(tourDatesQuery(tour.id));
  const choice = useChosenDate(dates);
  const canBook = useCanBook();
  useSeen(tour.id, () => ({
    name: "tour_viewed",
    subjectId: tour.id,
    props: { price: listedPrice(tour) },
  }));

  return (
    <div data-paper>
      <div className="mx-auto max-w-page px-4 pt-3 pb-11 sm:px-6 md:pb-16">
        <Link
          to="/tours"
          className="inline-flex min-h-11 items-center gap-1 rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline"
        >
          <ChevronLeft className="size-4" aria-hidden />
          All tours
        </Link>
        <div className="mt-1">
          <Gallery images={tour.images} title={tour.title} />
        </div>

        <div className={COLUMNS}>
          <div className="grid min-w-0 gap-7">
            <div>
              <h1 className="text-[clamp(1.75rem,4vw,2.625rem)] leading-[1.15] font-bold tracking-[-0.02em] wrap-anywhere">
                {tour.title}
              </h1>
              <div className="mt-1 flex flex-wrap items-center gap-x-5.5">
                <Link
                  to={toursPath({ destination: tour.destination.slug })}
                  className="inline-flex min-h-11 items-center gap-1.5 rounded-control text-[0.9375rem] font-medium text-primary underline underline-offset-4 hover:no-underline"
                >
                  <MapPin className="size-4.5" aria-hidden />
                  {tour.destination.name}, {countryName(tour.destination.country_code)}
                </Link>
                <ApprovedProvider
                  name={tour.provider.business_name}
                  spelledOut
                  className="text-[0.9375rem]"
                />
                <Rating average={tour.average_rating} count={tour.review_count} />
              </div>
            </div>
            <Facts tour={tour} />
          </div>

          <BookingCard tour={tour} dates={dates} choice={choice} canBook={canBook} />

          <div className="grid min-w-0 gap-9 lg:col-start-1 lg:gap-10">
            <Block title="About this tour">
              <LongText text={tour.description} />
            </Block>
            {/* The edge can still hold an answer from before tours had features. */}
            {(tour as Partial<Tour>).features?.length ? (
              <Block title="Good to know">
                <Features keys={tour.features} />
              </Block>
            ) : null}
            <Included tour={tour} />
            {tour.cancellation_terms ? (
              <Block title="Cancellation">
                <CancellationBar terms={tour.cancellation_terms} />
              </Block>
            ) : null}
            <Block title="Reviews">
              <TourReviews tourId={tour.id} />
            </Block>
            <Provider provider={tour.provider} />
          </div>
        </div>
      </div>
      <MoreTours tour={tour} />
      {canBook && (choice.chosen || choice.missing) ? (
        <BookingBar tour={tour} choice={choice} />
      ) : null}
    </div>
  );
}

function Block({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <h2 id={id} className="mb-3.5 text-[1.3125rem] leading-snug font-bold sm:text-2xl">
        {title}
      </h2>
      {children}
    </section>
  );
}

const FOLD_AT = 1200;

/** Keeps the provider's line breaks, and folds a very long text. */
function LongText({ text, className }: { text: string; className?: string }) {
  const [open, setOpen] = useState(false);
  const folds = text.length > FOLD_AT;
  return (
    <>
      <p
        className={cn(
          "max-w-prose leading-relaxed wrap-anywhere whitespace-pre-line",
          folds && !open && "line-clamp-12",
          className,
        )}
      >
        {text}
      </p>
      {folds ? (
        <Button
          variant="link"
          className="mt-2"
          aria-expanded={open}
          onClick={() => setOpen((value) => !value)}
        >
          {open ? "Show less" : "Read more"}
        </Button>
      ) : null}
    </>
  );
}

function Facts({ tour }: { tour: Tour }) {
  const facts = [
    { Icon: Clock, name: "Length", value: formatDays(tour.duration_days) },
    {
      Icon: Users,
      name: "Group size",
      value: tour.max_group_size === 1 ? "1 person" : `Up to ${tour.max_group_size} people`,
    },
    { Icon: Shapes, name: "Type of tour", value: tour.category.name },
    { Icon: MapPin, name: "Meeting point", value: tour.meeting_point },
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-5 gap-y-4.5 border-y border-border-strong py-5 xl:grid-cols-4">
      {facts.map(({ Icon, name, value }) => (
        <div key={name} className="min-w-0">
          <dt className="flex items-center gap-1.5 text-sm text-muted-foreground">
            <Icon className="size-[1.0625rem] shrink-0 text-accent-text" aria-hidden />
            {name}
          </dt>
          <dd className="mt-0.5 font-semibold wrap-anywhere text-heading">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Included({ tour }: { tour: Tour }) {
  const lists = [
    { title: "Included", items: tour.included_items, Icon: Check, tone: "text-success" },
    { title: "Not included", items: tour.excluded_items, Icon: X, tone: "text-muted-foreground" },
  ].filter((list) => list.items.length > 0);
  if (lists.length === 0) return null;
  return (
    <Block title="What you get">
      <div className="grid gap-6 sm:grid-cols-2">
        {lists.map(({ title, items, Icon, tone }) => (
          <div key={title} className="min-w-0">
            <h3 className="mb-2.5 font-semibold">{title}</h3>
            <ul className="grid gap-2">
              {items.map((item, index) => (
                <li key={index} className="flex gap-2.5">
                  <Icon
                    className={cn("mt-1 size-4 shrink-0", tone)}
                    strokeWidth={2.5}
                    aria-hidden
                  />
                  <span className="min-w-0 wrap-anywhere">{item}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </Block>
  );
}

function Provider({ provider }: { provider: Tour["provider"] }) {
  const [logoFailed, setLogoFailed] = useState(false);
  return (
    <Block title="Your provider">
      <div className="flex gap-4.5">
        {provider.logo_url && !logoFailed ? (
          <img
            src={provider.logo_url}
            alt=""
            loading="lazy"
            onError={() => setLogoFailed(true)}
            className="size-15 shrink-0 rounded-card border border-border object-contain"
          />
        ) : (
          <span
            aria-hidden
            className="grid size-15 shrink-0 place-items-center rounded-card bg-primary text-xl font-bold text-accent"
          >
            {initials(provider.business_name)}
          </span>
        )}
        <div className="min-w-0">
          <p className="text-lg font-semibold wrap-anywhere text-heading">
            {provider.business_name}
          </p>
          {provider.location ? (
            <p className="text-[0.9375rem] wrap-anywhere text-muted-foreground">
              {provider.location}
            </p>
          ) : null}
          <p className="mt-1 flex gap-1.5 text-[0.9375rem]">
            <ShieldCheck className="mt-0.5 size-5 shrink-0 text-accent-text" aria-hidden />
            Our team checked this company before its first tour went live.
          </p>
          {provider.description ? (
            <LongText text={provider.description} className="mt-2 text-[0.9375rem]" />
          ) : null}
        </div>
      </div>
    </Block>
  );
}
