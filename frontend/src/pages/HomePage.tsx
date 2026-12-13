import { useQuery } from "@tanstack/react-query";
import { Briefcase, CalendarCheck, ChevronRight, Compass, MapPin, ShieldCheck } from "lucide-react";
import { type ReactNode, useId } from "react";
import { Link } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { destinationsQuery, tourRowQuery } from "@/features/tours/api";
import { FeaturedTourCard, TourCard, TourCardSkeleton } from "@/features/tours/components/TourCard";
import { toursPath } from "@/features/tours/paths";
import { countryName } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { HeroSearch } from "./HeroSearch";

const POINTS = [
  {
    Icon: ShieldCheck,
    title: "Approved providers only",
    text: "Every company is checked by our team before it can list a tour.",
  },
  {
    Icon: CalendarCheck,
    title: "Request, then confirm",
    text: "Send a booking request. The provider confirms it, and you can cancel while it waits.",
  },
  {
    Icon: Briefcase,
    title: "Run tours? List them",
    text: "Create packages, set dates and places, and answer requests from one dashboard.",
  },
];

const FEATURED = tourRowQuery({ featured: true, sort: "popularity", limit: 3 });
const NEWEST = tourRowQuery({ sort: "newest", limit: 8 });

function Section({
  title,
  action,
  children,
}: {
  title: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="mt-12">
      <div className="mb-5 flex items-baseline justify-between gap-4">
        <h2 id={id} className="text-[clamp(1.25rem,2.5vw,1.75rem)] leading-[1.3] font-bold">
          {title}
        </h2>
        {action}
      </div>
      {children}
    </section>
  );
}

export function HomePage() {
  useDocumentTitle(null);
  const { user } = useAuth();

  return (
    <>
      <section className="relative isolate bg-footer px-4 pt-14 pb-28 text-center text-white sm:px-6 md:pt-24 md:pb-32">
        {/* A navy night-sky wash stands in for the hero photo until real tour photos exist. */}
        <div
          aria-hidden
          className="absolute inset-0 -z-10 bg-[radial-gradient(ellipse_at_70%_20%,rgb(64_224_208/0.28),transparent_55%),radial-gradient(ellipse_at_15%_90%,rgb(10_74_122/0.9),transparent_60%),linear-gradient(160deg,#0a4a7a_0%,#003366_45%,#0d2b45_100%)]"
        />
        <h1 className="mx-auto max-w-3xl text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.2] font-bold tracking-[0.02em] text-white">
          Find your next tour, booked with local experts
        </h1>
        <p className="mx-auto mt-3 max-w-xl text-[clamp(0.95rem,2vw,1.05rem)] font-light text-balance text-white/90">
          Day trips, desert nights and city walks from providers we approve ourselves.
        </p>
      </section>

      <div className="mx-auto max-w-page px-4 pb-14 sm:px-6">
        <div className="relative -mt-16">
          <HeroSearch />
        </div>
        <HomeTours />
        <Section title="How it works">
          <ul className="grid gap-4 md:grid-cols-3">
            {POINTS.map(({ Icon, title, text }) => (
              <li
                key={title}
                className="rounded-card border border-border bg-surface p-6 shadow-card"
              >
                <span className="grid size-11 place-items-center rounded-button bg-primary text-accent">
                  <Icon className="size-5" aria-hidden />
                </span>
                <h3 className="mt-4 text-lg font-semibold">{title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{text}</p>
              </li>
            ))}
          </ul>
          {user ? null : (
            <div className="mt-6 flex flex-wrap gap-3">
              <Button asChild>
                <Link to="/register">Create an account</Link>
              </Button>
              <Button asChild variant="outline">
                <Link to="/register?as=provider">List your tours</Link>
              </Button>
            </div>
          )}
        </Section>
      </div>
    </>
  );
}

/** The tour rows. They load side by side, and a row with nothing to show is left out. */
function HomeTours() {
  const featured = useQuery(FEATURED);
  const newest = useQuery(NEWEST);
  const destinations = useQuery(destinationsQuery);

  const failed = newest.isLoadingError ? newest : featured.isLoadingError ? featured : null;
  if (failed) {
    return (
      <Section title="Tours">
        <LoadError
          title="The tours didn't load"
          error={failed.error}
          retrying={newest.isFetching || featured.isFetching}
          onRetry={() => {
            if (newest.isError) void newest.refetch();
            if (featured.isError) void featured.refetch();
          }}
        />
      </Section>
    );
  }
  if (newest.data?.length === 0) {
    return (
      <div className="mt-12">
        <EmptyState icon={<Compass aria-hidden />} title="The first tours are on their way">
          Our providers are preparing their packages. Come back soon to see them here.
        </EmptyState>
      </div>
    );
  }

  return (
    <>
      {featured.data?.length === 0 ? null : (
        <Section title="Featured tours">
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,18rem),1fr))] gap-4">
            {featured.data
              ? featured.data.map((tour) => <FeaturedTourCard key={tour.id} tour={tour} eager />)
              : [0, 1, 2].map((i) => <Skeleton key={i} className="h-72 rounded-panel sm:h-80" />)}
          </div>
        </Section>
      )}

      {destinations.data?.length ? (
        <Section title="Destinations">
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {destinations.data.slice(0, 12).map((destination) => (
              <li key={destination.id}>
                <Link
                  to={toursPath({ destination: destination.slug })}
                  className="flex items-center gap-3 rounded-card border border-border bg-surface p-3 shadow-card transition-colors hover:border-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2"
                >
                  <span className="grid size-11 shrink-0 place-items-center rounded-button bg-primary-soft text-primary">
                    <MapPin className="size-5" aria-hidden />
                  </span>
                  <span className="min-w-0">
                    <span className="block truncate font-semibold text-heading">
                      {destination.name}
                    </span>{" "}
                    <span className="block truncate text-sm text-muted-foreground">
                      {countryName(destination.country_code)}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      <Section
        title="New tours"
        action={
          <Link
            to="/tours"
            className="inline-flex shrink-0 items-center gap-1 rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            See all tours
            <ChevronRight className="size-4" aria-hidden />
          </Link>
        }
      >
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {newest.data
            ? newest.data.map((tour) => (
                <li key={tour.id}>
                  <TourCard tour={tour} />
                </li>
              ))
            : [0, 1, 2, 3].map((i) => (
                <li key={i}>
                  <TourCardSkeleton />
                </li>
              ))}
        </ul>
      </Section>
    </>
  );
}
