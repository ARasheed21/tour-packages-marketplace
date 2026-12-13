import { Ban, CheckCircle2, CircleSlash, Clock, Flag, type LucideIcon } from "lucide-react";

import { cn } from "@/lib/cn";

import type { BookingStatus } from "../api";
import { STATUS_LABEL } from "../status";

const LOOK: Record<BookingStatus, { Icon: LucideIcon; box: string; icon: string }> = {
  pending: { Icon: Clock, box: "bg-primary-soft", icon: "text-primary" },
  accepted: { Icon: CheckCircle2, box: "bg-success-soft", icon: "text-success" },
  completed: { Icon: Flag, box: "bg-surface-muted", icon: "text-accent-text" },
  rejected: { Icon: CircleSlash, box: "bg-danger-soft", icon: "text-danger" },
  cancelled: { Icon: Ban, box: "bg-surface-muted", icon: "text-muted-foreground" },
};

export function StatusBadge({
  status,
  label = STATUS_LABEL[status],
}: {
  status: BookingStatus;
  label?: string;
}) {
  const { Icon, box, icon } = LOOK[status];
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap",
        box,
      )}
    >
      <Icon className={cn("size-3.5", icon)} aria-hidden />
      {label}
    </span>
  );
}
