import {
  Archive,
  CircleAlert,
  CirclePause,
  Clock,
  EyeOff,
  Globe,
  type LucideIcon,
  Pencil,
} from "lucide-react";

import { cn } from "@/lib/cn";

import type { TourStatus } from "../api";
import { TOUR_STATUS_LABEL } from "./status";

const LOOK: Record<TourStatus, { Icon: LucideIcon; box: string; icon: string }> = {
  draft: { Icon: Pencil, box: "bg-surface-muted", icon: "text-muted-foreground" },
  pending_review: { Icon: Clock, box: "bg-primary-soft", icon: "text-primary" },
  published: { Icon: Globe, box: "bg-success-soft", icon: "text-success" },
  rejected: { Icon: CircleAlert, box: "bg-danger-soft", icon: "text-danger" },
  unpublished: { Icon: CirclePause, box: "bg-surface-muted", icon: "text-muted-foreground" },
  hidden: { Icon: EyeOff, box: "bg-danger-soft", icon: "text-danger" },
  archived: { Icon: Archive, box: "bg-surface-muted", icon: "text-muted-foreground" },
};

export function TourStatusBadge({ status }: { status: TourStatus }) {
  const { Icon, box, icon } = LOOK[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap",
        box,
      )}
    >
      <Icon className={cn("size-3.5", icon)} aria-hidden />
      {TOUR_STATUS_LABEL[status]}
    </span>
  );
}
