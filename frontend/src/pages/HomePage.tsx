import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Compass } from "lucide-react";
import { useId } from "react";
import { Link } from "react-router";

import hero1280 from "@/assets/hero-1280.webp";
import hero1920 from "@/assets/hero-1920.webp";
import heroPhone from "@/assets/hero-phone.webp";
import { useAuth } from "@/auth/AuthContext";
import { Button } from "@/components/ui/button";
import { EmptyState, LoadError } from "@/components/ui/states";
import { tourRowQuery } from "@/features/tours/api";
import { TourCard, TourCardSkeleton } from "@/features/tours/components/TourCard";
import { useDocumentTitle } from "@/lib/use-document-title";

import { Destinations } from "./home/Destinations";
import { FeaturedTours } from "./home/FeaturedTours";
import { HeroSearch } from "./home/HeroSearch";
import { HomeSection } from "./home/HomeSection";
import { DESTINATIONS_ID, SECTION_TITLE } from "./home/titles";

const STEPS = [
  {
    title: "Pick a tour and a date",
    text: "See the price, the places left and the cancellation terms before you ask.",
  },
  {
    title: "Send a request",
    text: "You don't pay now, and you can cancel for free while it waits.",
  },
  {
    title: "The provider confirms",
    text: "You get their answer by email and in your account.",
  },
];

const FEATURED = tourRowQuery({ featured: true, sort: "popularity", limit: 3 });
const NEWEST = tourRowQuery({ sort: "newest", limit: 6 });

export function HomePage() {
  useDocumentTitle(null);
  const { status } = useAuth();
  return (
    <div data-paper>
      <Hero />
      <HomeTours />
      <HowItWorks />
      {status === "signedOut" ? <ListYourTours /> : null}
    </div>
  );
}

/**
 * Sailing boats on the Nile at Aswan. On wide screens the photo fills the hero, and the header
 * lies on top of it. Below that it is under the search, and fades into the navy above.
 */
function Hero() {
  return (
    <section
      data-hero
      className="relative isolate -mt-[calc(4rem+1px)] bg-primary pt-16 md:min-h-[min(700px,100svh)]"
    >
      <div aria-hidden className="absolute inset-x-0 bottom-0 -z-10 h-84 md:inset-0 md:h-auto">
        <picture>
          <source
            media="(min-width: 768px)"
            srcSet={`${hero1280} 1280w, ${hero1920} 1920w`}
            sizes="100vw"
          />
          <img
            src={heroPhone}
            alt=""
            fetchPriority="high"
            className="size-full object-cover object-bottom md:object-[50%_40%]"
          />
        </picture>
        <div className="absolute inset-0 bg-linear-to-b from-primary to-transparent to-55% md:bg-[linear-gradient(to_bottom,rgb(0_30_60/0.7),transparent_45%),linear-gradient(to_right,rgb(0_30_60/0.78),rgb(0_30_60/0.55)_45%,transparent_85%)]" />
      </div>
      <div className="mx-auto grid max-w-page gap-4.5 px-4 pt-7 pb-68 sm:px-6 md:gap-5.5 md:pt-14 md:pb-18">
        <h1 className="max-w-105 text-[2.25rem] leading-[1.1] font-bold tracking-[-0.02em] text-white md:text-[2.75rem] lg:max-w-155 lg:text-[3.75rem]">
          Find your next tour, booked with local experts
        </h1>
        <p className="max-w-115 text-white md:text-[1.1875rem] md:leading-normal">
          Day trips, desert nights and city walks from providers we approve ourselves.
        </p>
        <div className="max-w-190 md:mt-3.5 lg:max-w-240">
          <HeroSearch />
        </div>
      </div>
      <PhotoCredit />
    </section>
  );
}

/** The photo's license asks for its author, the license and what was changed. */
function PhotoCredit() {
  const link =
    "inline-block py-2 underline underline-offset-2 hover:no-underline focus-visible:outline-2";
  return (
    <p className="absolute right-0 bottom-0 rounded-tl-control bg-[rgb(0_20_40/0.72)] px-2.5 text-xs text-white">
      Photo:{" "}
      <a
        href="https://commons.wikimedia.org/wiki/File:Nile_River,_Feluccas,_Aswan,_Egypt.jpg"
        className={link}
      >
        Vyacheslav Argenberg
      </a>
      ,{" "}
      <a href="https://creativecommons.org/licenses/by/4.0/" className={link}>
        CC BY 4.0
      </a>
      , cropped
    </p>
  );
}

/** The tour rows. They load side by side, and a row with nothing to show is left out. */
function HomeTours() {
  const featured = useQuery(FEATURED);
  const newest = useQuery(NEWEST);

  const failed = newest.isLoadingError ? newest : featured.isLoadingError ? featured : null;
  if (failed) {
    return (
      <HomeSection id={DESTINATIONS_ID} title="Tours">
        <LoadError
          title="The tours didn't load"
          error={failed.error}
          retrying={newest.isFetching || featured.isFetching}
          onRetry={() => {
            if (newest.isError) void newest.refetch();
            if (featured.isError) void featured.refetch();
          }}
        />
      </HomeSection>
    );
  }
  if (newest.data?.length === 0) {
    return (
      <div id={DESTINATIONS_ID} className="mx-auto max-w-page px-4 py-11 sm:px-6 md:py-16">
        <EmptyState icon={<Compass aria-hidden />} title="The first tours are on their way">
          Our providers are preparing their packages. Come back soon to see them here.
        </EmptyState>
      </div>
    );
  }

  return (
    <>
      <Destinations
        tours={featured.data && newest.data ? [...featured.data, ...newest.data] : undefined}
      />
      <FeaturedTours tours={featured.data} />
      <HomeSection
        title="New tours"
        action={
          <Link
            to="/tours"
            className="inline-flex min-h-11 items-center gap-2 rounded-control text-[0.9375rem] font-semibold text-primary underline-offset-4 hover:underline"
          >
            See all tours
            <ArrowRight className="size-4.5" aria-hidden />
          </Link>
        }
      >
        <ul className="grid gap-x-7 gap-y-8 sm:grid-cols-2 lg:grid-cols-3">
          {newest.data
            ? newest.data.map((tour) => (
                <li key={tour.id}>
                  <TourCard tour={tour} />
                </li>
              ))
            : [0, 1, 2].map((i) => (
                <li key={i}>
                  <TourCardSkeleton />
                </li>
              ))}
        </ul>
      </HomeSection>
    </>
  );
}

function HowItWorks() {
  return (
    <div className="bg-band">
      <HomeSection title="How booking works">
        <ol className="grid gap-6 md:grid-cols-3 md:gap-10">
          {STEPS.map(({ title, text }, index) => (
            <li key={title} className="flex gap-4 md:flex-col">
              <span
                aria-hidden
                className="grid size-12 shrink-0 place-items-center rounded-full bg-primary text-xl font-bold text-accent"
              >
                {index + 1}
              </span>
              <div>
                <h3 className="text-[1.1875rem] leading-snug font-semibold">{title}</h3>
                <p className="mt-1 max-w-xs text-[0.9375rem] leading-relaxed text-muted-foreground">
                  {text}
                </p>
              </div>
            </li>
          ))}
        </ol>
      </HomeSection>
    </div>
  );
}

function ListYourTours() {
  const titleId = useId();
  return (
    <section aria-labelledby={titleId} className="mx-auto max-w-page px-4 py-11 sm:px-6 md:py-16">
      <div className="grid items-center gap-x-12 gap-y-5 rounded-panel bg-primary p-6 text-white md:grid-cols-[1fr_auto] md:p-11">
        <div className="grid gap-3">
          <h2 id={titleId} className={`${SECTION_TITLE} text-white`}>
            Do you run tours?
          </h2>
          <p className="max-w-150 text-white/85">
            Create packages, set dates and places, and answer requests from one dashboard. We check
            every company before its first tour goes live.
          </p>
        </div>
        <Button
          asChild
          size="lg"
          variant="accent"
          className="justify-self-start font-bold focus-visible:outline-white"
        >
          <Link to="/register?as=provider">List your tours</Link>
        </Button>
      </div>
    </section>
  );
}
