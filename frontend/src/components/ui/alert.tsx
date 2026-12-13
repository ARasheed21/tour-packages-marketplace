import { cva, type VariantProps } from "class-variance-authority";
import { AlertCircle, CheckCircle2, Info } from "lucide-react";
import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

const alertVariants = cva(
  "flex gap-3 rounded-card border p-4 text-sm [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0",
  {
    variants: {
      tone: {
        info: "border-primary/25 bg-primary-soft text-foreground [&_svg]:text-primary",
        success: "border-success/30 bg-success-soft text-foreground [&_svg]:text-success",
        danger: "border-danger/30 bg-danger-soft text-foreground [&_svg]:text-danger",
      },
    },
    defaultVariants: { tone: "info" },
  },
);

const ICONS = { info: Info, success: CheckCircle2, danger: AlertCircle };

export function Alert({
  tone = "info",
  className,
  children,
  ...props
}: ComponentProps<"div"> & VariantProps<typeof alertVariants>) {
  const Icon = ICONS[tone ?? "info"];
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={cn(alertVariants({ tone }), className)}
      {...props}
    >
      <Icon aria-hidden />
      <div className="grid gap-1">{children}</div>
    </div>
  );
}
