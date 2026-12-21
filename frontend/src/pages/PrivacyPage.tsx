import type { ReactNode } from "react";

import { useDocumentTitle } from "@/lib/use-document-title";

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="grid gap-2 text-sm leading-relaxed text-muted-foreground">{children}</div>
    </section>
  );
}

/** What we keep about people and why. Google sign-in requires a page like this. */
export function PrivacyPage() {
  useDocumentTitle("Privacy");
  return (
    <article className="mx-auto grid max-w-2xl gap-8 px-4 py-10 sm:py-14">
      <header>
        <h1 className="text-2xl font-bold">Privacy</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          What this marketplace keeps about you, why, and for how long.
        </p>
      </header>
      <Part title="What we keep">
        <p>
          Your name, email address and, if you give it, your phone number. A password is kept only
          as a one-way fingerprint. Providers also give their business details.
        </p>
        <p>
          Your bookings, reviews and messages about them, so travelers and providers can do business
          with each other.
        </p>
        <p>
          If you sign in with Google, we receive your name, email address and Google&apos;s account
          number for you. We never see your Google password, and we ask for nothing else.
        </p>
      </Part>
      <Part title="Security records">
        <p>
          When you sign in, we note the kind of device and browser (such as &ldquo;Chrome on
          Windows&rdquo;) and the wider area of your internet address, so you can see and end your
          sign-ins under My profile. Important actions are recorded with your address. Addresses and
          devices are removed after 90 days.
        </p>
      </Part>
      <Part title="Cookies">
        <p>
          Only the ones needed to keep you signed in, and a short-lived one while you sign in with
          Google. No advertising or tracking cookies.
        </p>
      </Part>
      <Part title="Who sees it">
        <p>
          The provider of a tour you book sees your name and the details of that booking. We do not
          sell your data or share it with advertisers. It is stored with our hosting providers, who
          keep it for us.
        </p>
      </Part>
      <Part title="Your choices">
        <p>
          You can change your details under My profile, disconnect Google there, and sign out of any
          device. To get a copy of your data or have your account deleted, reply to any email you
          received from us.
        </p>
      </Part>
    </article>
  );
}
