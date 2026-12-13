import { Link } from "react-router";

import { cn } from "@/lib/cn";

/** Round links over a list, one for each way to narrow it down. */
export function FilterLinks({
  label,
  links,
}: {
  label: string;
  links: readonly { to: string; text: string; current: boolean }[];
}) {
  return (
    <nav aria-label={label} className="mb-5">
      <ul className="flex flex-wrap gap-2">
        {links.map(({ to, text, current }) => (
          <li key={text}>
            <Link
              to={to}
              preventScrollReset
              aria-current={current ? "page" : undefined}
              className={cn(
                "inline-flex h-10 items-center rounded-full border px-4 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2",
                current
                  ? "border-primary bg-primary text-primary-foreground"
                  : "border-input bg-surface text-foreground hover:border-primary",
              )}
            >
              {text}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
