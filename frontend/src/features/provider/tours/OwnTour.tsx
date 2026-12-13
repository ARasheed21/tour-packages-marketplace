import { useQuery } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink, useParams } from "react-router";

import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { LoadOne } from "@/components/ui/load-one";
import { EmptyState } from "@/components/ui/states";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type OwnTour, ownTourQuery } from "../api";
import { ownDatesPath, ownTourPath, ownToursPath } from "../paths";
import { TourStatusBadge } from "./TourStatusBadge";

/** Loads the tour named in the address, with its name and the links between its pages on top. */
export function OwnTourFrame({ children }: { children: (tour: OwnTour) => ReactNode }) {
  const { tourId = "" } = useParams();
  return (
    <div className="mx-auto max-w-page px-4 py-6 sm:px-6 sm:py-8">
      {isUuid(tourId) ? (
        <Loaded key={tourId} id={tourId}>
          {children}
        </Loaded>
      ) : (
        <OwnTourGone />
      )}
    </div>
  );
}

function Loaded({ id, children }: { id: string; children: (tour: OwnTour) => ReactNode }) {
  return (
    <LoadOne query={useQuery(ownTourQuery(id))} what="tour" gone={<OwnTourGone />}>
      {(tour) => (
        <>
          <TourHeader tour={tour} />
          <div className="mt-6">{children(tour)}</div>
        </>
      )}
    </LoadOne>
  );
}

function TourHeader({ tour }: { tour: OwnTour }) {
  const links = [
    { to: ownTourPath(tour.id), label: "Details and photos" },
    { to: ownDatesPath(tour.id), label: "Dates" },
  ];
  return (
    <>
      <BackLink to={ownToursPath()}>My tours</BackLink>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="min-w-0 text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold wrap-anywhere">
          {tour.title}
        </h1>
        <TourStatusBadge status={tour.status} />
      </div>
      <nav aria-label="Pages of this tour" className="mt-4">
        <ul className="inline-flex gap-1 rounded-button border border-border-strong bg-surface p-1">
          {links.map(({ to, label }) => (
            <li key={to}>
              <NavLink
                to={to}
                end
                className="flex h-9 items-center rounded-control px-4 text-sm font-medium text-muted-foreground hover:text-primary focus-visible:outline-2 aria-[current=page]:bg-primary-soft aria-[current=page]:font-semibold aria-[current=page]:text-primary"
              >
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </>
  );
}

function OwnTourGone() {
  useDocumentTitle("Tour not found");
  return (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title="We couldn't find this tour"
      action={
        <Button asChild>
          <Link to={ownToursPath()}>See my tours</Link>
        </Button>
      }
    >
      It may be deleted or belong to another business, or the address is mistyped.
    </EmptyState>
  );
}
