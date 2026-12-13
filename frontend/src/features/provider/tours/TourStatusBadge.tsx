import { Archive, CircleAlert, CirclePause, Clock, EyeOff, Globe, Pencil } from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";

import type { TourStatus } from "../api";
import { TOUR_STATUS_LABEL } from "./status";

const LOOK: Record<TourStatus, BadgeLook> = {
  draft: { Icon: Pencil, tone: "neutral" },
  pending_review: { Icon: Clock, tone: "info" },
  published: { Icon: Globe, tone: "success" },
  rejected: { Icon: CircleAlert, tone: "danger" },
  unpublished: { Icon: CirclePause, tone: "neutral" },
  hidden: { Icon: EyeOff, tone: "danger" },
  archived: { Icon: Archive, tone: "neutral" },
};

export function TourStatusBadge({
  status,
  label = TOUR_STATUS_LABEL[status],
}: {
  status: TourStatus;
  label?: string;
}) {
  return <Badge look={LOOK[status]}>{label}</Badge>;
}
