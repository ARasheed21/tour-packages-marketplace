import * as Dialog from "@radix-ui/react-dialog";
import { Briefcase, Compass, Home, LogIn, LogOut, MapPin, Menu, UserPlus, X } from "lucide-react";
import { useState } from "react";
import { Link, NavLink } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { useLogout } from "@/auth/use-logout";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { cn } from "@/lib/cn";

import { accountMenu, type NavItem } from "./nav";
import { useAtTop } from "./use-at-top";
import { UserMenu } from "./UserMenu";

function mainLinks(signedIn: boolean): NavItem[] {
  const links: NavItem[] = [
    { to: "/", label: "Home", Icon: Home },
    { to: "/tours", label: "Tours", Icon: Compass },
    { to: "/#destinations", label: "Destinations", Icon: MapPin },
  ];
  if (!signedIn)
    links.push({ to: "/register?as=provider", label: "List your tours", Icon: Briefcase });
  return links;
}

/** A link to a part of a page, or with a choice made on it, is never "the current page". */
function isPartOfPage(to: string): boolean {
  return /[?#]/.test(to);
}

/** Links with an underline that grows on hover. */
const desktopLink =
  "relative py-1 text-[0.9375rem] font-medium text-primary over-hero:text-white after:absolute after:-bottom-1 after:left-0 after:h-0.5 after:w-0 after:bg-primary over-hero:after:bg-accent after:transition-[width] after:duration-250 hover:after:w-full focus-visible:outline-2 focus-visible:outline-offset-4 over-hero:focus-visible:outline-white aria-[current=page]:after:w-full";

export function SiteHeader() {
  const { user, status } = useAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const logout = useLogout();
  const links = mainLinks(Boolean(user));
  const atTop = useAtTop();

  const onLogout = () => {
    setDrawerOpen(false);
    logout();
  };

  return (
    <header
      data-top={atTop || undefined}
      className="sticky top-0 z-40 border-b border-border-strong bg-surface/95 backdrop-blur transition-colors print:hidden over-hero:border-transparent over-hero:bg-transparent over-hero:backdrop-blur-none"
    >
      <div className="mx-auto flex h-16 max-w-nav items-center justify-between gap-4 px-4 sm:px-8">
        <Logo />

        <nav
          aria-label="Main"
          className="hidden items-center gap-[clamp(1rem,2.5vw,2.2rem)] md:flex"
        >
          {/* The logo leads home. */}
          {links.slice(1).map(({ to, label }) =>
            isPartOfPage(to) ? (
              <Link key={to} to={to} className={desktopLink}>
                {label}
              </Link>
            ) : (
              <NavLink key={to} to={to} className={desktopLink}>
                {label}
              </NavLink>
            ),
          )}
        </nav>

        <div className="flex items-center gap-2">
          {/* Somebody else signing in starts with a bell of their own. */}
          {user ? <NotificationBell key={user.id} /> : null}
          <div className="hidden items-center gap-2 md:flex">
            {status === "loading" ? (
              <span className="size-10" aria-hidden />
            ) : user ? (
              <UserMenu user={user} />
            ) : (
              <>
                <Button
                  asChild
                  variant="ghost"
                  className="text-primary over-hero:text-white over-hero:hover:bg-white/15 over-hero:focus-visible:outline-white"
                >
                  <Link to="/login">Log in</Link>
                </Button>
                <Button
                  asChild
                  className="over-hero:bg-white over-hero:text-primary over-hero:shadow-none over-hero:hover:bg-primary-soft over-hero:focus-visible:outline-white"
                >
                  <Link to="/register">Sign up</Link>
                </Button>
              </>
            )}
          </div>

          <Dialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
            <Dialog.Trigger asChild>
              <button
                type="button"
                className="grid size-11 place-items-center rounded-button bg-primary-soft text-primary focus-visible:outline-2 focus-visible:outline-offset-2 md:hidden over-hero:bg-[rgb(0_30_60/0.55)] over-hero:text-white over-hero:focus-visible:outline-white"
                aria-label="Open menu"
              >
                <Menu className="size-5" aria-hidden />
              </button>
            </Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className="fixed inset-0 z-50 bg-[rgb(0_20_40/0.55)] backdrop-blur-sm" />
              <Dialog.Content className="fixed inset-y-0 left-0 z-50 flex w-[min(320px,88vw)] flex-col bg-surface shadow-overlay focus:outline-none">
                <div className="flex items-center justify-between bg-linear-135 from-primary to-primary-light px-5 py-5 text-white">
                  <div>
                    <Dialog.Title className="text-base font-semibold text-white">
                      {user ? user.name : "Menu"}
                    </Dialog.Title>
                    <Dialog.Description className="text-xs text-white/75">
                      {user ? user.email : "Browse, sign in or join"}
                    </Dialog.Description>
                  </div>
                  <Dialog.Close
                    className="grid size-9 place-items-center rounded-full bg-white/15 hover:bg-white/25 focus-visible:outline-2 focus-visible:outline-white"
                    aria-label="Close menu"
                  >
                    <X className="size-4" aria-hidden />
                  </Dialog.Close>
                </div>
                <nav aria-label="Mobile" className="grid gap-2 overflow-y-auto p-4">
                  {[
                    ...links,
                    ...(user ? accountMenu(user.role) : []),
                    ...(!user && status !== "loading"
                      ? [
                          { to: "/login", label: "Log in", Icon: LogIn },
                          { to: "/register", label: "Sign up", Icon: UserPlus },
                        ]
                      : []),
                  ].map((item) => (
                    <DrawerLink key={item.to} {...item} onClick={() => setDrawerOpen(false)} />
                  ))}
                  {user ? (
                    <button
                      type="button"
                      onClick={onLogout}
                      className="mt-2 flex items-center gap-3 rounded-[14px] bg-danger-soft p-3 text-sm font-semibold text-danger-hover"
                    >
                      <span className="grid size-10 place-items-center rounded-control bg-surface">
                        <LogOut className="size-[18px]" aria-hidden />
                      </span>
                      Log out
                    </button>
                  ) : null}
                </nav>
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
        </div>
      </div>
    </header>
  );
}

function DrawerLink({ to, label, Icon, onClick }: NavItem & { onClick: () => void }) {
  const look = (isActive: boolean) =>
    cn(
      "flex items-center gap-3 rounded-[14px] border p-3 text-sm font-semibold text-primary",
      isActive ? "border-primary bg-primary-soft" : "border-border bg-surface-muted",
    );
  const content = (
    <>
      <span className="grid size-10 place-items-center rounded-control bg-surface text-primary shadow-card">
        <Icon className="size-[18px]" aria-hidden />
      </span>
      {label}
    </>
  );
  return isPartOfPage(to) ? (
    <Link to={to} onClick={onClick} className={look(false)}>
      {content}
    </Link>
  ) : (
    <NavLink
      to={to}
      end={to !== "/tours"}
      onClick={onClick}
      className={({ isActive }) => look(isActive)}
    >
      {content}
    </NavLink>
  );
}
