import { Ban, CheckCircle2 } from "lucide-react";

import { Badge, type BadgeLook } from "@/components/ui/badge";

import type { UserStatus } from "../api";
import { USER_STATUS_LABEL } from "./status";

const LOOK: Record<UserStatus, BadgeLook> = {
  active: { Icon: CheckCircle2, tone: "success" },
  suspended: { Icon: Ban, tone: "danger" },
};

export function UserStatusBadge({ status }: { status: UserStatus }) {
  return <Badge look={LOOK[status]}>{USER_STATUS_LABEL[status]}</Badge>;
}
