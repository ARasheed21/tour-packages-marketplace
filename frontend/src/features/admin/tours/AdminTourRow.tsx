import { Star } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Cell, CellGroup, type Columns, ListRow } from "@/components/ui/list-panel";
import { RowPhoto } from "@/features/provider/tours/OwnTourRow";
import { listedAt } from "@/features/provider/tours/status";
import { TourStatusBadge } from "@/features/provider/tours/TourStatusBadge";
import { formatDays, formatMoment, formatPrice } from "@/lib/format";

import type { AdminTour } from "../api";
import { onePath } from "../paths";
import { ADMIN_TOUR_LABEL } from "./status";

export function AdminTourBadges({ tour }: { tour: AdminTour }) {
  return (
    <>
      <TourStatusBadge status={tour.status} label={ADMIN_TOUR_LABEL[tour.status]} />
      {tour.is_featured ? <Badge look={{ Icon: Star, tone: "done" }}>Featured</Badge> : null}
    </>
  );
}

export function AdminTourRow({
  tour,
  heading,
  columns,
}: {
  tour: AdminTour;
  heading?: "h2" | "h3";
  columns?: Columns;
}) {
  return (
    <ListRow
      columns={columns}
      heading={heading}
      to={onePath("tours", tour.id)}
      title={tour.title}
      lead={<RowPhoto photo={tour.images[0]} />}
      end={<AdminTourBadges tour={tour} />}
    >
      <Cell>{tour.provider.business_name}</Cell>
      <CellGroup>
        <Cell tone="muted">{tour.destination?.name}</Cell>
        <Cell tone="muted">
          {tour.duration_days === null ? null : formatDays(tour.duration_days)}
        </Cell>
        <Cell tone="strong">
          {tour.price_per_person === null
            ? null
            : formatPrice(tour.price_per_person, tour.currency) + listedAt(tour)}
        </Cell>
      </CellGroup>
      {tour.status === "pending_review" && tour.submitted_at ? (
        <Cell tone="muted" wide>
          Sent {formatMoment(tour.submitted_at)}
        </Cell>
      ) : null}
    </ListRow>
  );
}
