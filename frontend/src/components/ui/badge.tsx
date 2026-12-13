import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/cn";

/** How a state is drawn. The words next to the icon say the same, so colour is never alone. */
export interface BadgeLook {
  Icon: LucideIcon;
  tone: keyof typeof TONES;
}

const TONES = {
  neutral: { box: "bg-surface-muted", icon: "text-muted-foreground" },
  info: { box: "bg-primary-soft", icon: "text-primary" },
  success: { box: "bg-success-soft", icon: "text-success" },
  danger: { box: "bg-danger-soft", icon: "text-danger" },
  done: { box: "bg-surface-muted", icon: "text-accent-text" },
};

/** A state in a few words, such as "Live". */
export function Badge({ look: { Icon, tone }, children }: { look: BadgeLook; children: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold sm:whitespace-nowrap",
        TONES[tone].box,
      )}
    >
      <Icon className={cn("size-3.5 shrink-0", TONES[tone].icon)} aria-hidden />
      {children}
    </span>
  );
}
