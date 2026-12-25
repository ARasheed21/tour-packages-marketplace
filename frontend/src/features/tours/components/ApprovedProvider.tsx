import { ShieldCheck } from "lucide-react";

import { cn } from "@/lib/cn";

/** Who runs the tour. Only providers our team has approved have tours that visitors can see. */
export function ApprovedProvider({
  name,
  spelledOut = false,
  onNavy = false,
  className,
}: {
  name: string;
  /** Says "approved provider" in words, where the mark is seen for the first time. */
  spelledOut?: boolean;
  onNavy?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex min-w-0 items-center gap-1.5 text-sm",
        onNavy ? "text-white/85" : "text-muted-foreground",
        className,
      )}
    >
      <ShieldCheck
        className={cn("size-[1.0625rem] shrink-0", onNavy ? "text-accent" : "text-accent-text")}
        aria-hidden
      />
      <span className="min-w-0 wrap-anywhere">
        {name}
        <span className={spelledOut ? undefined : "sr-only"}>, approved provider</span>
      </span>
    </span>
  );
}
