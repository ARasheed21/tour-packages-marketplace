import * as Dialog from "@radix-ui/react-dialog";
import { ExternalLink, Menu, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { Logo } from "@/components/brand/Logo";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { cn } from "@/lib/cn";

import type { NavItem } from "./nav";
import { UserMenu } from "./UserMenu";

/** The menu stays while people move around, so its numbers have to be asked for again. */
export const COUNT_AGAIN = 5 * 60_000;

export interface WorkLink extends NavItem {
  /** How many things wait there. Nothing is shown for none, or while it isn't known. */
  waiting?: number;
}

export interface WorkGroup {
  /** The first group needs no name. */
  title?: string;
  links: readonly WorkLink[];
}

interface Props {
  /** Such as "Provider". */
  label: string;
  /** The very first link is the start page of the area. */
  groups: readonly WorkGroup[];
  /** The addresses that the bar on phones shows. The others are behind "More". */
  main: readonly string[];
  children: ReactNode;
}

/**
 * The frame of the provider and the admin pages: a menu at the side, and on narrow screens a bar
 * at the bottom. The public header and footer aren't there, "View website" leads back to them.
 */
export function WorkFrame({ label, groups, main, children }: Props) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const side = useRef<HTMLElement>(null);
  // On a low screen the link of this page can be out of sight in a long menu.
  useEffect(() => {
    const menu = side.current;
    const link = menu?.querySelector<HTMLElement>("[aria-current=page]");
    if (!menu || !link) return;
    const { top, bottom } = link.getBoundingClientRect();
    if (top < 0) menu.scrollTop += top - 16;
    else if (bottom > menu.clientHeight) menu.scrollTop += bottom - menu.clientHeight + 16;
  }, [pathname]);
  return (
    <div className="flex flex-1 lg:grid lg:grid-cols-[15rem_minmax(0,1fr)] print:block">
      <nav
        ref={side}
        aria-label={label}
        className="sticky top-0 hidden h-dvh flex-col overflow-y-auto bg-primary px-3 pt-4 pb-3 text-white lg:flex print:hidden"
      >
        <div className="px-2 pb-3">
          <Logo tone="light" />
        </div>
        <WorkMenu groups={groups} />
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-40 flex h-16 items-center justify-between gap-4 border-b border-border-strong bg-surface/95 px-4 backdrop-blur sm:px-6 print:hidden">
          <div className="lg:invisible">
            <Logo />
          </div>
          {user ? (
            <div className="flex items-center gap-2">
              <NotificationBell key={user.id} />
              <UserMenu user={user} />
            </div>
          ) : null}
        </header>
        <main id="main" tabIndex={-1} className="flex-1 focus:outline-none">
          {children}
        </main>
        <PhoneBar label={label} groups={groups} main={main} />
      </div>
    </div>
  );
}

function isStart(groups: readonly WorkGroup[], to: string): boolean {
  return groups[0]?.links[0]?.to === to;
}

function Waiting({ count, className }: { count: number | undefined; className: string }) {
  if (!count) return null;
  return (
    <>
      {/* Keeps the words apart when they are read aloud. */}{" "}
      <span
        className={cn(
          "grid h-5 min-w-5 place-items-center rounded-full px-1.5 text-xs font-bold tabular-nums",
          className,
        )}
      >
        <span aria-hidden>{count > 99 ? "99+" : count}</span>
        <span className="sr-only">({count} waiting)</span>
      </span>
    </>
  );
}

function WorkMenu({ groups, onChoose }: Pick<Props, "groups"> & { onChoose?: () => void }) {
  const look =
    "flex min-h-9 items-center gap-3 rounded-control px-2.5 py-1.5 text-sm font-medium text-white/85 transition-colors hover:bg-white/10 hover:text-white focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-white aria-[current=page]:bg-white/15 aria-[current=page]:font-semibold aria-[current=page]:text-white max-lg:min-h-11 [&_svg]:size-[1.125rem] [&_svg]:shrink-0 aria-[current=page]:[&_svg]:text-accent";
  return (
    <>
      <div className="grid gap-3">
        {groups.map(({ title, links }) => (
          <div key={title ?? ""}>
            {title ? (
              <p aria-hidden className="px-2.5 pb-1 text-xs font-medium text-white/70">
                {title}
              </p>
            ) : null}
            <ul aria-label={title} className="grid gap-0.5 max-lg:sm:grid-cols-2">
              {links.map(({ to, label: text, Icon, waiting }) => (
                <li key={to}>
                  <NavLink to={to} end={isStart(groups, to)} onClick={onChoose} className={look}>
                    <Icon aria-hidden />
                    <span className="min-w-0 flex-1">{text}</span>
                    <Waiting count={waiting} className="bg-accent text-accent-foreground" />
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
      <div className="mt-auto pt-4">
        <Link to="/" onClick={onChoose} className={look}>
          <ExternalLink aria-hidden />
          View website
        </Link>
      </div>
    </>
  );
}

function PhoneBar({ label, groups, main }: Omit<Props, "children">) {
  const [open, setOpen] = useState(false);
  // A turned tablet can get the menu at the side, which this one would cover.
  useEffect(() => {
    if (!open) return;
    const wide = window.matchMedia("(width >= 64rem)");
    const close = () => {
      if (wide.matches) setOpen(false);
    };
    wide.addEventListener("change", close);
    return () => wide.removeEventListener("change", close);
  }, [open]);
  const links = groups.flatMap((group) => group.links);
  const shown = main.flatMap((to) => links.find((link) => link.to === to) ?? []);
  const others = links.filter(({ to }) => !main.includes(to));
  const { pathname } = useLocation();
  const amongOthers = others.some(({ to }) => pathname === to || pathname.startsWith(`${to}/`));
  const waiting = others.reduce((sum, link) => sum + (link.waiting ?? 0), 0);
  const look =
    "relative flex h-14 w-full flex-col items-center justify-center gap-1 text-xs font-medium text-muted-foreground focus-visible:outline-2 focus-visible:-outline-offset-2 [&:is([aria-current=page],[aria-current=true])]:font-semibold [&:is([aria-current=page],[aria-current=true])]:text-primary [&_svg]:size-5";
  const number =
    "absolute top-0.5 left-1/2 ml-1 h-[1.125rem] min-w-[1.125rem] bg-primary px-1 text-white";
  return (
    <div
      data-phone-bar
      className="sticky bottom-0 z-30 border-t border-border-strong bg-surface pb-[env(safe-area-inset-bottom)] lg:hidden print:hidden"
    >
      <nav aria-label={`${label}, main pages`}>
        <ul className="mx-auto grid max-w-xl grid-cols-5">
          {shown.map(({ to, label: text, Icon, waiting: count }) => (
            <li key={to} className="min-w-0">
              <NavLink to={to} end={isStart(groups, to)} className={look}>
                <Icon aria-hidden />
                {text}
                <Waiting count={count} className={number} />
              </NavLink>
            </li>
          ))}
          <li className="min-w-0">
            <Dialog.Root open={open} onOpenChange={setOpen}>
              <Dialog.Trigger aria-current={amongOthers || undefined} className={look}>
                <Menu aria-hidden />
                More
                <Waiting count={waiting} className={number} />
              </Dialog.Trigger>
              <Dialog.Portal>
                <Dialog.Content
                  aria-describedby={undefined}
                  className="fixed inset-0 z-50 flex flex-col overflow-y-auto bg-primary px-3 pt-3 pb-6 text-white focus:outline-none"
                >
                  <div className="flex items-center justify-between pb-2 pl-2.5">
                    <Dialog.Title className="text-lg font-semibold text-white">
                      All pages
                    </Dialog.Title>
                    <Dialog.Close
                      aria-label="Close menu"
                      className="grid size-11 place-items-center rounded-button hover:bg-white/10 focus-visible:outline-2 focus-visible:outline-white"
                    >
                      <X className="size-5" aria-hidden />
                    </Dialog.Close>
                  </div>
                  <nav aria-label={label} className="flex flex-1 flex-col">
                    <WorkMenu groups={groups} onChoose={() => setOpen(false)} />
                  </nav>
                </Dialog.Content>
              </Dialog.Portal>
            </Dialog.Root>
          </li>
        </ul>
      </nav>
    </div>
  );
}
