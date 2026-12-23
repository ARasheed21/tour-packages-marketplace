import { ChevronLeft } from "lucide-react";
import { Link } from "react-router";

/** The way to the list a page belongs to, above its title. */
export function BackLink({ to, children }: { to: string; children: string }) {
  return (
    <Link
      to={to}
      className="inline-flex items-center gap-1 rounded-control py-1 text-sm font-semibold text-primary underline-offset-4 hover:underline print:hidden"
    >
      <ChevronLeft className="size-4" aria-hidden />
      {children}
    </Link>
  );
}
