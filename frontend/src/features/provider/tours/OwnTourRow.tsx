import { Link } from "react-router";

import { Cell, CellGroup, type Columns, ListRow } from "@/components/ui/list-panel";
import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { formatDays, formatPrice } from "@/lib/format";

import type { OwnTour } from "../api";
import { ownDatesPath, ownTourPath } from "../paths";
import { listedAt } from "./status";
import { TourStatusBadge } from "./TourStatusBadge";

/** The first photo of a tour, small. */
export function RowPhoto({ photo }: { photo: OwnTour["images"][number] | undefined }) {
  return (
    <div className="h-12 w-16 shrink-0 overflow-hidden rounded-control">
      <TourPhoto photo={photo} sizes={PHOTO_SIZES.line} alt="" />
    </div>
  );
}

/** One of the provider's tours. The title's link covers the row; "Dates" lies above it. */
export function OwnTourRow({
  tour,
  columns,
  heading,
}: {
  tour: OwnTour;
  columns?: Columns;
  heading?: "h2" | "h3";
}) {
  return (
    <ListRow
      columns={columns}
      heading={heading}
      to={ownTourPath(tour.id)}
      title={tour.title}
      lead={<RowPhoto photo={tour.images[0]} />}
      end={
        <>
          <TourStatusBadge status={tour.status} />
          <Link
            to={ownDatesPath(tour.id)}
            aria-label={`Dates of ${tour.title}`}
            className="relative z-10 rounded-control p-1 font-semibold text-primary underline-offset-4 hover:underline"
          >
            Dates
          </Link>
        </>
      }
    >
      <CellGroup>
        <Cell tone="muted">{tour.destination?.name}</Cell>
        <Cell tone="muted">
          {tour.duration_days === null ? null : formatDays(tour.duration_days)}
        </Cell>
      </CellGroup>
      {tour.price_per_person === null ? (
        <Cell tone="muted">No price yet</Cell>
      ) : (
        <Cell>
          <span className="font-semibold">{formatPrice(tour.price_per_person, tour.currency)}</span>{" "}
          per person{listedAt(tour)}
        </Cell>
      )}
    </ListRow>
  );
}
