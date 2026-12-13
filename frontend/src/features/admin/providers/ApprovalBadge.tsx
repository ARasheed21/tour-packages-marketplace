import { Ban, CheckCircle2, CircleSlash, Clock } from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";

import type { ApprovalStatus } from "../api";
import { APPROVAL_LABEL } from "./status";

const LOOK: Record<ApprovalStatus, BadgeLook> = {
  pending: { Icon: Clock, tone: "info" },
  approved: { Icon: CheckCircle2, tone: "success" },
  rejected: { Icon: CircleSlash, tone: "neutral" },
  suspended: { Icon: Ban, tone: "danger" },
};

export function ApprovalBadge({ status }: { status: ApprovalStatus }) {
  return <Badge look={LOOK[status]}>{APPROVAL_LABEL[status]}</Badge>;
}
