import { useQuery } from "@tanstack/react-query";
import { Check, ChevronLeft, Clock, MapPin, Shapes, Users, X } from "lucide-react";
import { type ReactNode, useEffect, useId, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LoadError, Skeleton } from "@/components/ui/states";
import { cn } from "@/lib/cn";
import { countryName, formatDays, formatPrice } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type Tour, tourQuery } from "./api";
import { Gallery } from "./components/Gallery";
import { Rating } from "./components/Rating";
import { TourDates } from "./components/TourDates";
import { TourReviews } from "./components/TourReviews";
import { tourPath, toursPath } from "./paths";

const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function TourPage() {
  const { tourId = "" } = useParams();
  // The API answers 422 to an id that can't be one. For a visitor it is simply not there.
  return UUID.test(tourId) ? <LoadedTour key={tourId} tourId={tourId} /> : <TourGone />;
}

function LoadedTour({ tourId }: { tourId: string }) {
  const tour = useQuery(tourQuery(tourId));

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

function TourGone() {
  useDocumentTitle("Tour not available");
  return (
    <div className="mx-auto flex max-w-lg flex-col items-center px-4 py-20 text-center">
      <h1 className="text-2xl font-bold">This tour is not available</h1>
      <p className="mt-2 text-muted-foreground">
        The provider may have taken it offline, or the address is mistyped.
      </p>
      <Button asChild className="mt-6">
        <Link to="/tours">See all tours</Link>
      </Button>
    </div>
  );
}

function TourSkeleton() {
  return (
    <div role="status" className="mx-auto max-w-page px-4 py-8 sm:px-6">
      <span className="sr-only">Loading the tour</span>
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="mt-3 h-5 w-1/3" />
      <Skeleton className="mt-6 h-64 rounded-panel sm:h-96 lg:h-[28rem]" />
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
        { replace: true, preventScrollReset: true },
      );
    }
  }, [navigate, path, slug, tour.slug]);
}

function TourDetails({ tour }: { tour: Tour }) {
  useDocumentTitle(tour.title);
  useCorrectAddress(tour);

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
              <span className="text-3xl font-bold text-accent-text">
                {formatPrice(tour.price_per_person, tour.currency)}
              </span>{" "}
              per person
            </p>
            <Block title="Dates" className="mt-5" small>
              <TourDates tourId={tour.id} />
            </Block>
            <Alert className="mt-5">
              <p>Online booking opens soon.</p>
            </Alert>
          </Card>
        </aside>

        <div className="grid min-w-0 gap-9 lg:col-start-1 lg:row-start-1">
          <Facts tour={tour} />
          <Block title="About this tour">
            <LongText text={tour.description} />
          </Block>
          <Included tour={tour} />
          {tour.cancellation_policy ? (
            <Block title="Cancellation">
              <LongText text={tour.cancellation_policy} />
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
function LongText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const folds = text.length > FOLD_AT;
  return (
    <>
      <p
        className={cn(
          "max-w-prose leading-relaxed wrap-anywhere whitespace-pre-line",
          folds && !open && "line-clamp-12",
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
        <div key={name} className="flex gap-3">
          <span className="grid size-11 shrink-0 place-items-center rounded-button bg-surface text-primary shadow-card">
            <Icon className="size-5" aria-hidden />
          </span>
          <div className="min-w-0">
            <dt className="text-sm text-muted-foreground">{name}</dt>
            <dd className="font-medium wrap-anywhere">{value}</dd>
          </div>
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
        {provider.logo_url?.startsWith("https://") && !logoFailed ? (
          <img
            src={provider.logo_url}
            alt=""
            loading="lazy"
            // The logo may sit on any website, which need not know who looks at which tour.
            referrerPolicy="no-referrer"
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
            <p className="mt-2 text-sm leading-relaxed wrap-anywhere whitespace-pre-line">
              {provider.description}
            </p>
          ) : null}
        </div>
      </Card>
    </Block>
  );
}
