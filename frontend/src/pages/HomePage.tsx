import { Briefcase, CalendarCheck, ShieldCheck } from "lucide-react";
import { Link } from "react-router";

import { useAuth } from "@/auth/AuthContext";
import { homeFor } from "@/auth/roles";
import { Button } from "@/components/ui/button";
import { useDocumentTitle } from "@/lib/use-document-title";

const POINTS = [
  {
    Icon: ShieldCheck,
    title: "Approved providers only",
    text: "Every company is checked by our team before it can list a tour.",
  },
  {
    Icon: CalendarCheck,
    title: "Request, then confirm",
    text: "Send a booking request. The provider confirms it, and you can cancel while it waits.",
  },
  {
    Icon: Briefcase,
    title: "Run tours? List them",
    text: "Create packages, set dates and places, and answer requests from one dashboard.",
  },
];

/** A first home page. Phase 2 adds the tour search bar and the tour rows under the hero. */
export function HomePage() {
  useDocumentTitle(null);
  const { user } = useAuth();

  return (
    <>
      <section className="relative isolate flex h-[45vh] max-h-[560px] min-h-[300px] items-center justify-center overflow-hidden bg-footer px-6 text-center text-white md:h-[60vh] md:min-h-[360px]">
        {/* A navy night-sky wash stands in for the hero photo until real tour photos exist. */}
        <div
          aria-hidden
          className="absolute inset-0 -z-10 bg-[radial-gradient(ellipse_at_70%_20%,rgb(64_224_208/0.28),transparent_55%),radial-gradient(ellipse_at_15%_90%,rgb(10_74_122/0.9),transparent_60%),linear-gradient(160deg,#0a4a7a_0%,#003366_45%,#0d2b45_100%)]"
        />
        <div className="max-w-3xl">
          <h1 className="text-[clamp(1.75rem,4vw,2.75rem)] leading-[1.2] font-bold tracking-[0.02em] text-white [text-shadow:0_2px_12px_rgb(0_0_0/0.4)]">
            Find your next tour, booked with local experts
          </h1>
          <p className="mx-auto mt-3 max-w-xl text-[clamp(0.95rem,2vw,1.05rem)] font-light text-white/90">
            Day trips, desert nights and city walks from providers we approve ourselves.
          </p>
          <div className="mt-7 flex flex-wrap justify-center gap-3">
            {user ? (
              <Button asChild size="lg" variant="accent">
                <Link to={homeFor(user.role)}>Go to my account</Link>
              </Button>
            ) : (
              <>
                <Button asChild size="lg" variant="accent">
                  <Link to="/register">Create an account</Link>
                </Button>
                <Button asChild size="lg" variant="inverse">
                  <Link to="/register?as=provider">List your tours</Link>
                </Button>
              </>
            )}
          </div>
        </div>
      </section>

      <section aria-labelledby="how-title" className="mx-auto max-w-page px-4 py-12 sm:px-6">
        <h2
          id="how-title"
          className="mb-6 text-[clamp(1.25rem,2.5vw,1.75rem)] leading-[1.3] font-bold"
        >
          How it works
        </h2>
        <ul className="grid gap-4 md:grid-cols-3">
          {POINTS.map(({ Icon, title, text }) => (
            <li
              key={title}
              className="rounded-card border border-border bg-surface p-6 shadow-card"
            >
              <span className="grid size-11 place-items-center rounded-button bg-primary text-accent">
                <Icon className="size-5" aria-hidden />
              </span>
              <h3 className="mt-4 text-lg font-semibold">{title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{text}</p>
            </li>
          ))}
        </ul>
      </section>
    </>
  );
}
