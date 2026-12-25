import { Link } from "react-router";

import { SITE_NAME } from "@/lib/use-document-title";

/** A placeholder wordmark until the business has its own logo and name. */
export function Logo({ tone = "dark" }: { tone?: "dark" | "light" }) {
  return (
    <Link
      to="/"
      className="flex items-center gap-2 rounded-control focus-visible:outline-2 focus-visible:outline-offset-4 over-hero:focus-visible:outline-white"
    >
      <span
        aria-hidden
        className="grid size-9 place-items-center rounded-[10px] bg-primary text-accent"
      >
        <svg
          viewBox="0 0 24 24"
          className="size-5"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <path d="M3 20h18" />
          <path d="M5 20 10.5 8l3 6 2-3L19 20" />
          <circle cx="17" cy="5" r="1.6" />
        </svg>
      </span>
      <span
        className={
          tone === "dark"
            ? "text-lg font-bold text-primary over-hero:text-white"
            : "text-lg font-bold text-white"
        }
      >
        {SITE_NAME}
      </span>
    </Link>
  );
}
