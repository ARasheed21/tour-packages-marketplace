import { Star } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { listedAt } from "@/features/provider/tours/status";
import { TourStatusBadge } from "@/features/provider/tours/TourStatusBadge";
import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { formatDays, formatMoment, formatPrice } from "@/lib/format";

import type { AdminTour } from "../api";
import { RowCard } from "../components/RowCard";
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

export function AdminTourRow({ tour, heading }: { tour: AdminTour; heading?: "h2" | "h3" }) {
  const facts = [
    tour.destination?.name,
    tour.duration_days === null ? null : formatDays(tour.duration_days),
    tour.price_per_person === null
      ? null
      : formatPrice(tour.price_per_person, tour.currency) + listedAt(tour),
  ].filter(Boolean);
  return (
    <RowCard
      heading={heading}
      to={onePath("tours", tour.id)}
      title={tour.title}
      lead={
        <div className="size-20 shrink-0 overflow-hidden rounded-button sm:h-24 sm:w-32">
          <TourPhoto photo={tour.images[0]} sizes={PHOTO_SIZES.row} alt="" />
        </div>
      }
      badge={<AdminTourBadges tour={tour} />}
    >
      <p className="wrap-anywhere">{tour.provider.business_name}</p>
      {facts.length ? (
        <p className="wrap-anywhere text-muted-foreground">{facts.join(", ")}</p>
      ) : null}
      {tour.status === "pending_review" && tour.submitted_at ? (
        <p className="text-muted-foreground">Sent {formatMoment(tour.submitted_at)}</p>
      ) : null}
    </RowCard>
  );
}
