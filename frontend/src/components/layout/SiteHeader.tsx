import * as Dialog from "@radix-ui/react-dialog";
import { Briefcase, Compass, Home, LogIn, LogOut, Menu, UserPlus, X } from "lucide-react";
import { useState } from "react";
import { Link, NavLink } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { useLogout } from "@/auth/use-logout";
import { Logo } from "@/components/brand/Logo";
import { Button } from "@/components/ui/button";
import { NotificationBell } from "@/features/notifications/NotificationBell";
import { cn } from "@/lib/cn";

import { accountMenu, type NavItem } from "./nav";
import { UserMenu } from "./UserMenu";

function mainLinks(signedIn: boolean): NavItem[] {
  const links: NavItem[] = [
    { to: "/", label: "Home", Icon: Home },
    { to: "/tours", label: "Tours", Icon: Compass },
  ];
  if (!signedIn)
    links.push({ to: "/register?as=provider", label: "List your tours", Icon: Briefcase });
  return links;
}

/** Uppercase links with an underline that grows on hover, as on the reference site. */
const desktopLink =
  "relative py-1 text-xs font-semibold tracking-[0.02em] text-primary uppercase after:absolute after:-bottom-1 after:left-0 after:h-0.5 after:w-0 after:bg-primary after:transition-[width] after:duration-250 hover:after:w-full focus-visible:outline-2 focus-visible:outline-offset-4 aria-[current=page]:after:w-full";

export function SiteHeader() {
  const { user, status } = useAuth();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const logout = useLogout();
  const links = mainLinks(Boolean(user));

  const onLogout = () => {
    setDrawerOpen(false);
    logout();
  };

  return (
    <header className="sticky top-0 z-40 border-b border-border-strong bg-background/95 backdrop-blur supports-backdrop-filter:bg-background/85 print:hidden">
      <div className="mx-auto flex h-16 max-w-nav items-center justify-between gap-4 px-4 sm:px-8">
        <Logo />

        <nav
          aria-label="Main"
          className="hidden items-center gap-[clamp(1rem,2.5vw,2.2rem)] md:flex"
        >
          {links.map(({ to, label }) =>
            // A link with a query (such as the provider sign-up) is never "the current page".
            to.includes("?") ? (
              <Link key={to} to={to} className={desktopLink}>
                {label}
              </Link>
            ) : (
              <NavLink key={to} to={to} end={to !== "/tours"} className={desktopLink}>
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
                <Button asChild variant="ghost" size="sm" className="text-primary">
                  <Link to="/login">Log in</Link>
                </Button>
                <Button asChild size="sm">
                  <Link to="/register">Sign up</Link>
                </Button>
              </>
            )}
          </div>

          <Dialog.Root open={drawerOpen} onOpenChange={setDrawerOpen}>
            <Dialog.Trigger asChild>
              <button
                type="button"
                className="grid size-[42px] place-items-center rounded-button border border-border-strong bg-surface text-primary md:hidden"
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
                  ].map(({ to, label, Icon }) => (
                    <NavLink
                      key={to}
                      to={to}
                      end={to !== "/tours"}
                      onClick={() => setDrawerOpen(false)}
                      className={({ isActive }) =>
                        cn(
                          "flex items-center gap-3 rounded-[14px] border p-3 text-sm font-semibold text-primary",
                          isActive
                            ? "border-primary bg-primary-soft"
                            : "border-border bg-surface-muted",
                        )
                      }
                    >
                      <span className="grid size-10 place-items-center rounded-control bg-surface text-primary shadow-card">
                        <Icon className="size-[18px]" aria-hidden />
                      </span>
                      {label}
                    </NavLink>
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
