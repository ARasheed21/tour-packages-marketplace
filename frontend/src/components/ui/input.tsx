import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

/** Filled light-grey fields that turn white with a navy ring on focus, as on the reference site. */
const FIELD =
  "w-full min-w-0 rounded-input border border-input bg-field text-base font-medium text-foreground transition-[background-color,border-color,box-shadow] placeholder:font-normal placeholder:text-muted-foreground hover:border-[#b8c4d4] focus-visible:border-primary focus-visible:bg-surface focus-visible:ring-3 focus-visible:ring-primary/15 focus-visible:outline-none disabled:cursor-not-allowed disabled:border-dashed disabled:opacity-60 aria-invalid:border-danger aria-invalid:focus-visible:ring-danger/15 sm:text-sm";

export function Input({ className, type = "text", ...props }: ComponentProps<"input">) {
  return <input type={type} className={cn(FIELD, "h-12 px-4", className)} {...props} />;
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn(FIELD, "min-h-24 px-4 py-3", className)} {...props} />;
}
