import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";

import { cn } from "@/lib/cn";

export interface FilterLink {
  to: string;
  text: string;
  current: boolean;
}

const LOOK =
  "flex h-12 items-center gap-1.5 border-b-2 text-sm whitespace-nowrap transition-colors hover:text-primary focus-visible:outline-2 focus-visible:-outline-offset-2";
const look = (current: boolean) =>
  cn(
    LOOK,
    current
      ? "border-primary font-semibold text-primary"
      : "border-transparent font-medium text-muted-foreground",
  );

/**
 * The ways to narrow a list down, on top of its panel. They are links, so the choice is in the
 * address. The ones that are seldom needed are in a menu at the end.
 */
export function FilterTabs({
  label,
  links,
  more = [],
}: {
  label: string;
  links: readonly FilterLink[];
  more?: readonly FilterLink[];
}) {
  const list = useRef<HTMLUListElement>(null);
  const current = links.find((link) => link.current)?.text;
  // On a phone the current one can be out of sight.
  useEffect(() => {
    const strip = list.current;
    const link = strip?.querySelector<HTMLElement>("[aria-current=page]");
    if (!strip || !link) return;
    strip.scrollLeft = link.offsetLeft - (strip.clientWidth - link.offsetWidth) / 2;
  }, [current]);

  const chosen = more.find((link) => link.current);
  return (
    <nav
      aria-label={label}
      className="flex items-center justify-between gap-4 border-b border-border px-4 sm:px-5"
    >
      <ul ref={list} className="relative flex min-w-0 gap-5 overflow-x-auto sm:gap-6">
        {links.map(({ to, text, current: isCurrent }) => (
          <li key={text} className="shrink-0">
            <Link
              to={to}
              preventScrollReset
              aria-current={isCurrent ? "page" : undefined}
              className={look(isCurrent)}
            >
              {text}
            </Link>
          </li>
        ))}
      </ul>
      {more.length ? (
        // Not modal, and inside the panel: the rest of the page stays there for screen readers.
        <DropdownMenu.Root modal={false}>
          <DropdownMenu.Trigger className={cn(look(chosen !== undefined), "shrink-0")}>
            {chosen ? (
              <>
                <span className="sr-only">Chosen state: </span>
                {chosen.text}
              </>
            ) : (
              "More states"
            )}
            <ChevronDown className="size-4" aria-hidden />
          </DropdownMenu.Trigger>
          <DropdownMenu.Content
            align="end"
            sideOffset={4}
            className="z-30 min-w-52 rounded-[14px] bg-surface p-1.5 shadow-menu"
          >
            {more.map(({ to, text, current: isCurrent }) => (
              <DropdownMenu.Item key={text} asChild>
                <Link
                  to={to}
                  preventScrollReset
                  aria-current={isCurrent ? "page" : undefined}
                  className="flex items-center justify-between gap-3 rounded-control px-3 py-2.5 text-sm font-medium text-foreground outline-none aria-[current=page]:text-primary data-highlighted:bg-primary-soft data-highlighted:text-primary"
                >
                  {text}
                  {isCurrent ? <Check className="size-4" aria-hidden /> : null}
                </Link>
              </DropdownMenu.Item>
            ))}
          </DropdownMenu.Content>
        </DropdownMenu.Root>
      ) : null}
    </nav>
  );
}
