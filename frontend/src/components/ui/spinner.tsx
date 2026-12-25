import { Loader2 } from "lucide-react";

/** As tall as the screen, so that the footer does not move through it when the page arrives. */
export function PageSpinner({ label }: { label: string }) {
  return (
    <div
      role="status"
      className="flex min-h-dvh items-start justify-center gap-2 pt-[18vh] text-muted-foreground"
    >
      <Loader2 className="size-5 animate-spin" aria-hidden />
      <span className="text-sm">{label}…</span>
    </div>
  );
}
