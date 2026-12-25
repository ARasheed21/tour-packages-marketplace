import { useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, Clock, MapPin, Shapes, Users, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { useSeen } from "@/analytics/AnalyticsContext";
import { ApiError } from "@/api/errors";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LoadError, Skeleton } from "@/components/ui/states";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";
import { cn } from "@/lib/cn";
import { countryName, formatDays, formatPrice } from "@/lib/format";
import { SAME_PAGE } from "@/lib/same-page";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type Tour, tourDatesQuery, tourQuery } from "./api";
import { BookTour } from "./components/BookTour";
import { Gallery } from "./components/Gallery";
import { Rating } from "./components/Rating";
import { TourDates } from "./components/TourDates";
import { TourGone } from "./components/TourGone";
import { TourReviews } from "./components/TourReviews";
import { tourPath, toursPath } from "./paths";
import { bookablePrice, listedPrice } from "./price";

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
      <div className="mx-auto max-w-page px-4 py-10 sm:px-6">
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
    <div role="status" className="mx-auto min-h-dvh max-w-page px-4 py-6 sm:px-6 sm:py-8">
      <span className="sr-only">Loading the tour</span>
      <Skeleton className="h-7 w-24" />
      <Skeleton className="mt-2 h-10 w-2/3" />
      <Skeleton className="mt-2 h-5 w-1/3" />
      <Skeleton className="mt-5 h-64 rounded-panel sm:h-96 lg:h-[28rem]" />
      <div className="mt-8 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Skeleton className="h-96 rounded-card lg:col-start-2 lg:row-start-1" />
        <div className="grid gap-4 lg:col-start-1 lg:row-start-1">
          <Skeleton className="h-28" />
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
  const path = tourPath(tour);
  useEffect(() => {
    if (slug !== tour.slug) {
      void navigate(
        { pathname: path, hash: window.location.hash },
        { replace: true, preventScrollReset: true, state: SAME_PAGE },
      );
    }
  }, [navigate, path, slug, tour.slug]);
}

function TourDetails({ tour }: { tour: Tour }) {
  useDocumentTitle(tour.title);
  useCorrectAddress(tour);
  const { data: dates } = useQuery(tourDatesQuery(tour.id));
  const { price, differs } = bookablePrice(tour, dates);
  useSeen(tour.id, () => ({
    name: "tour_viewed",
    subjectId: tour.id,
    props: { price: listedPrice(tour) },
  }));

  return (
    <div className="mx-auto max-w-page px-4 py-6 sm:px-6 sm:py-8">
      <Link
        to="/tours"
        className="inline-flex items-center gap-1 rounded-control py-1 text-sm font-semibold text-primary underline-offset-4 hover:underline"
      >
        <ChevronLeft className="size-4" aria-hidden />
        All tours
      </Link>
      <h1 className="mt-2 max-w-4xl text-[clamp(1.5rem,3vw,2.125rem)] leading-tight font-bold wrap-anywhere">
        {tour.title}
      </h1>
      <div className="mt-2 flex flex-wrap items-center gap-x-5 gap-y-1">
        <Link
          to={toursPath({ destination: tour.destination.slug })}
          className="inline-flex items-center gap-1.5 rounded-control text-sm font-medium text-primary underline-offset-4 hover:underline"
        >
          <MapPin className="size-4" aria-hidden />
          {tour.destination.name}, {countryName(tour.destination.country_code)}
        </Link>
        <Rating average={tour.average_rating} count={tour.review_count} />
      </div>

      <div className="mt-5">
        <Gallery images={tour.images} title={tour.title} />
      </div>

      {/* On phones the price and dates come first. From the desktop width they sit on the right. */}
      <div className="mt-8 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <aside className="lg:sticky lg:top-20 lg:col-start-2 lg:row-start-1">
          <Card className="p-5">
            <p className="text-sm text-muted-foreground">
              {differs ? "From " : null}
              <span className="text-3xl font-bold text-accent-text">
                {formatPrice(price, tour.currency)}
              </span>{" "}
              per person
            </p>
            <BookTour tour={tour} />
            <Block title="Dates" className="mt-5" small>
              <TourDates tour={tour} />
            </Block>
          </Card>
        </aside>

        <div className="grid min-w-0 gap-9 lg:col-start-1 lg:row-start-1">
          <Facts tour={tour} />
          <Block title="About this tour">
            <LongText text={tour.description} />
          </Block>
          <Included tour={tour} />
          {tour.cancellation_terms ? (
            <Block title="Cancellation">
              <CancellationTerms terms={tour.cancellation_terms} />
            </Block>
          ) : null}
          <Block title="Reviews">
            <TourReviews tourId={tour.id} />
          </Block>
          <Provider provider={tour.provider} />
        </div>
      </div>
    </div>
  );
}

function Block({
  title,
  small = false,
  className,
  children,
}: {
  title: string;
  small?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className={className}>
      <h2 id={id} className={cn("mb-3 font-semibold", small ? "text-base" : "text-xl")}>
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
    <dl className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
      {facts.map(({ Icon, name, value }) => (
        // Only names and values may be in here, so the picture is part of the name.
        <div key={name} className="relative min-h-11 min-w-0 pl-14">
          <dt className="text-sm text-muted-foreground">
            <span className="absolute top-0 left-0 grid size-11 place-items-center rounded-button bg-surface text-primary shadow-card">
              <Icon className="size-5" aria-hidden />
            </span>
            {name}
          </dt>
          <dd className="font-medium wrap-anywhere">{value}</dd>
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
    <div className="grid gap-8 sm:grid-cols-2">
      {lists.map(({ title, items, Icon, tone }) => (
        <Block key={title} title={title}>
          <ul className="grid gap-2.5">
            {items.map((item, index) => (
              <li key={index} className="flex gap-2.5">
                <Icon className={cn("mt-1 size-4 shrink-0", tone)} aria-hidden />
                <span className="min-w-0 wrap-anywhere">{item}</span>
              </li>
            ))}
          </ul>
        </Block>
      ))}
    </div>
  );
}

function Provider({ provider }: { provider: Tour["provider"] }) {
  const [logoFailed, setLogoFailed] = useState(false);
  return (
    <Block title="Your provider">
      <Card className="flex gap-4 p-5">
        {provider.logo_url && !logoFailed ? (
          <img
            src={provider.logo_url}
            alt=""
            loading="lazy"
            onError={() => setLogoFailed(true)}
            className="size-14 shrink-0 rounded-button border border-border object-contain"
          />
        ) : null}
        <div className="min-w-0">
          <p className="font-semibold wrap-anywhere">{provider.business_name}</p>
          {provider.location ? (
            <p className="text-sm wrap-anywhere text-muted-foreground">{provider.location}</p>
          ) : null}
          {provider.description ? (
            <LongText text={provider.description} className="mt-2 text-sm leading-relaxed" />
          ) : null}
        </div>
      </Card>
    </Block>
  );
}
