import { type ReactNode, useId, useState } from "react";

import { useAnalytics } from "@/analytics/AnalyticsContext";
import { Switch } from "@/components/ui/switch";
import { useDocumentTitle } from "@/lib/use-document-title";

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="grid gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      <div className="grid gap-2 text-sm leading-relaxed text-muted-foreground">{children}</div>
    </section>
  );
}

/** Turns counting off in this browser. That choice is all that is saved, and only once made. */
function CountingSwitch() {
  const analytics = useAnalytics();
  const [on, setOn] = useState(() => !analytics.optedOut());
  const refused = analytics.refusedByBrowser();
  const id = useId();
  return (
    <div className="mt-1 flex items-start gap-3 rounded-card border border-border bg-surface p-4">
      <Switch
        id={id}
        aria-describedby={`${id}-hint`}
        checked={on && !refused}
        disabled={refused}
        onChange={(event) => {
          analytics.setOptedOut(!event.target.checked);
          setOn(event.target.checked);
        }}
      />
      <div>
        <label htmlFor={id} className="font-medium text-foreground">
          Count my visits
        </label>
        <p id={`${id}-hint`}>
          {refused
            ? "Your browser asks websites not to follow you (Global Privacy Control), so we don't count you."
            : on
              ? "Turn this off and nothing more is counted in this browser."
              : "Nothing is counted in this browser. We saved this choice in it, and nothing else."}
        </p>
      </div>
    </div>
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
      <Part title="Paying online">
        <p>
          Some bookings are paid online. You then pay on the page of Paymob, a payment company in
          Egypt. We send it your name, email address, phone number, the name of the tour and the
          amount. We never see or keep your card number. We keep what was paid, when, and
          Paymob&apos;s number for the payment.
        </p>
        <p>
          Providers give us a bank account for their payouts. We keep it encrypted. Only our team
          can read it, to send the money, and every look is recorded. The receipt of a payout shows
          its bookings and the last four characters of the account, never who booked.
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
      <Part title="Searching">
        <p>
          What you type into the tour search is sent to Cloudflare, whose AI helps us understand it.
          We keep the text for 30 days, without your name or account, to answer the same search
          faster and to see what people don&apos;t find. If it has an email address or a phone
          number in it, we don&apos;t keep it. Please don&apos;t type personal details there.
        </p>
      </Part>
      <Part title="Counting visits">
        <p>
          We count which pages and tours are looked at, which filters are used and where a booking
          stops, so that we and our providers can make the tours better and set fair prices. With
          each count we keep the time, your country, the kind of device and the kind of website you
          came from. The words you search for are not part of it.
        </p>
        <p>
          We count visits, not people. There is no cookie, and we don&apos;t link a visit to your
          account. Your address and browser are turned into a code that changes every day, and the
          key to it is deleted after the day ends, so nobody can turn it back. Single counts are
          deleted after about 90 days; daily totals stay longer.
        </p>
        <CountingSwitch />
      </Part>
      <Part title="When something breaks">
        <p>
          If a page breaks in your browser, it tells us which page and where in our code, so we can
          repair it. It doesn&apos;t send what you typed, who you are or the address of the page.
        </p>
        <p>
          We watch how fast and how reliable our service is with Grafana Labs. It gets measurements,
          the steps our server took and our errors, for 14 days. We leave out names, email
          addresses, internet addresses, account numbers and everything you wrote.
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
