import { useEffect, useRef } from "react";
import { NavLink, useLocation } from "react-router";

/** The strip of links between the pages of one area, such as the provider's. Scrolls on phones. */
export function AreaNav({
  label,
  links,
}: {
  label: string;
  /** The first one is the start page of the area. */
  links: readonly { to: string; label: string }[];
}) {
  const { pathname } = useLocation();
  const list = useRef<HTMLUListElement>(null);

  // On a phone the page's own link can be far to the right, out of sight.
  useEffect(() => {
    const strip = list.current;
    const current = strip?.querySelector<HTMLElement>("[aria-current=page]");
    if (!strip || !current) return;
    strip.scrollLeft = current.offsetLeft - (strip.clientWidth - current.offsetWidth) / 2;
  }, [pathname]);

  return (
    <nav aria-label={label} className="border-b border-border-strong bg-surface print:hidden">
      <ul
        ref={list}
        className="relative mx-auto flex max-w-page gap-5 overflow-x-auto px-4 sm:gap-8 sm:px-6"
      >
        {links.map(({ to, label: text }, index) => (
          <li key={to} className="shrink-0">
            <NavLink
              to={to}
              end={index === 0}
              className="flex h-12 items-center border-y-2 border-transparent text-sm font-medium text-muted-foreground transition-colors hover:text-primary focus-visible:outline-2 focus-visible:-outline-offset-2 aria-[current=page]:border-b-primary aria-[current=page]:font-semibold aria-[current=page]:text-primary"
            >
              {text}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  );
}
