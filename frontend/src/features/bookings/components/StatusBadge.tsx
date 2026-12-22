import {
  Ban,
  CheckCircle2,
  CircleSlash,
  Clock,
  CreditCard,
  Flag,
  TimerOff,
  UserX,
} from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";

import type { BookingStatus } from "../api";
import { STATUS_LABEL } from "../status";

const LOOK: Record<BookingStatus, BadgeLook> = {
  pending: { Icon: Clock, tone: "info" },
  awaiting_payment: { Icon: CreditCard, tone: "info" },
  accepted: { Icon: CheckCircle2, tone: "success" },
  completed: { Icon: Flag, tone: "done" },
  no_show: { Icon: UserX, tone: "neutral" },
  rejected: { Icon: CircleSlash, tone: "danger" },
  expired: { Icon: TimerOff, tone: "neutral" },
  cancelled: { Icon: Ban, tone: "neutral" },
};

export function StatusBadge({
  status,
  label = STATUS_LABEL[status],
}: {
  status: BookingStatus;
  label?: string;
}) {
  return <Badge look={LOOK[status]}>{label}</Badge>;
}
