import { Link } from "react-router";

import { type AuthStatus, useAuth } from "@/auth/AuthContext";
import type { User } from "@/auth/session";
import { Logo } from "@/components/brand/Logo";
import { SITE_NAME } from "@/lib/use-document-title";

import { accountMenu } from "./nav";

interface Column {
  title: string;
  links: { to: string; label: string }[];
}

const BROWSE = { to: "/tours", label: "Browse tours" };
const PRIVACY = { to: "/privacy", label: "Privacy" };

/** Links that make sense for who is there. Until that is known, only those for everybody. */
function columns(status: AuthStatus, user: User | null): Column[] {
  if (user) {
    return [
      { title: "Tours", links: [BROWSE] },
      { title: "Your account", links: accountMenu(user.role) },
      { title: "Help", links: [PRIVACY] },
    ];
  }
  if (status === "loading") {
    return [
      { title: "Tours", links: [BROWSE] },
      { title: "Help", links: [PRIVACY] },
    ];
  }
  return [
    {
      title: "Travelers",
      links: [
        BROWSE,
        { to: "/register", label: "Create an account" },
        { to: "/login", label: "Log in" },
      ],
    },
    {
      title: "Providers",
      links: [
        { to: "/register?as=provider", label: "List your tours" },
        { to: "/login", label: "Provider log in" },
      ],
    },
    {
      title: "Help",
      links: [{ to: "/forgot-password", label: "Forgot password" }, PRIVACY],
    },
  ];
}

export function SiteFooter() {
  const { status, user } = useAuth();
  return (
    <footer className="mt-auto bg-footer px-6 py-11 text-white sm:px-10 print:hidden">
      <div className="mx-auto grid max-w-[1200px] gap-10 sm:grid-cols-2 lg:grid-cols-[220px_1fr_1fr_1fr]">
        <div className="grid content-start gap-3">
          <Logo tone="light" />
          <p className="text-[0.82rem] leading-relaxed text-footer-foreground">
            Tour packages from approved local providers. Prices in US dollars.
          </p>
        </div>
        {columns(status, user).map((column) => (
          <nav key={column.title} aria-label={column.title}>
            <h2 className="mb-3.5 text-[0.78rem] font-bold tracking-[0.08em] text-white uppercase">
              {column.title}
            </h2>
            <ul className="grid gap-2.5">
              {column.links.map((link) => (
                <li key={link.label}>
                  <Link
                    to={link.to}
                    className="text-[0.82rem] text-footer-foreground transition-colors hover:text-accent-deep focus-visible:outline-2 focus-visible:outline-accent"
                  >
                    {link.label}
                  </Link>
                </li>
              ))}
            </ul>
          </nav>
        ))}
      </div>
      <div className="mx-auto mt-10 max-w-[1200px] border-t border-white/12 pt-6 text-[0.78rem] text-footer-foreground">
        © {new Date().getFullYear()} {SITE_NAME}
      </div>
    </footer>
  );
}
