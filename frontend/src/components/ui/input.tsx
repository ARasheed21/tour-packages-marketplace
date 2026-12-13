import type { ComponentProps } from "react";

import { cn } from "@/lib/cn";

import { FIELD } from "./field";

export function Input({ className, type = "text", ...props }: ComponentProps<"input">) {
  return <input type={type} className={cn(FIELD, "h-12 px-4", className)} {...props} />;
}

export function Textarea({ className, ...props }: ComponentProps<"textarea">) {
  return <textarea className={cn(FIELD, "min-h-24 px-4 py-3", className)} {...props} />;
}
