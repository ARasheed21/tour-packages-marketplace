import { Loader2 } from "lucide-react";

export function PageSpinner({ label }: { label: string }) {
  return (
    <div
      role="status"
      className="flex min-h-[40vh] items-center justify-center gap-2 text-muted-foreground"
    >
      <Loader2 className="size-5 animate-spin" aria-hidden />
      <span className="text-sm">{label}…</span>
    </div>
  );
}
