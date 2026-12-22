import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { Alert } from "@/components/ui/alert";
import { Card } from "@/components/ui/card";
import { FilterLinks } from "@/components/ui/filter-links";
import { Section } from "@/components/ui/section";
import { LoadError, Skeleton } from "@/components/ui/states";
import { formatAgo, formatDate } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AnalyticsHealth, analyticsHealthQuery } from "../api";
import { formatBytes } from "../media/labels";
import { useFilters } from "../use-filters";
import { DROP_LABEL, EVENT_LABEL } from "./labels";

const PERIODS = ["7", "30", "90"] as const;

function number(value: number): string {
  return value.toLocaleString("en-US");
}

/** Whether counting works. What the numbers say about tours comes with the reports. */
export function AnalyticsPage() {
  useDocumentTitle("Analytics");
  const { pathWith, oneOf } = useFilters();
  const period = oneOf("days", PERIODS) ?? "7";
  const health = useQuery(analyticsHealthQuery(Number(period)));
  return (
    <DashboardShell
      title="Analytics"
      description="What was counted on the website, and whether counting works. Providers' and admins' own visits are not counted."
    >
      <FilterLinks
        label="Period"
        links={PERIODS.map((days) => ({
          to: pathWith({ days: days === "7" ? null : days }),
          text: `${days} days`,
          current: days === period,
        }))}
      />
      {health.data ? (
        <Health data={health.data} />
      ) : health.isError ? (
        <LoadError
          title="The report didn't load"
          error={health.error}
          retrying={health.isFetching}
          onRetry={() => void health.refetch()}
        />
      ) : (
        <div role="status" className="grid gap-4">
          <span className="sr-only">Loading the report</span>
          <Skeleton className="h-28 rounded-card" />
          <Skeleton className="h-64 rounded-card" />
        </div>
      )}
    </DashboardShell>
  );
}

function Health({ data }: { data: AnalyticsHealth }) {
  const from = (source: "web" | "server") => data.events.filter((e) => e.source === source);
  const web = from("web").reduce((sum, e) => sum + e.events, 0);
  const dropped = data.drops.reduce((sum, d) => sum + d.events, 0);
  return (
    <div className="grid gap-6">
      {data.collecting ? null : (
        <Alert tone="danger">
          Counting is switched off on the server (the setting ANALYTICS), so nothing new is counted.
        </Alert>
      )}
      <Card className="p-5 sm:p-6">
        <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          <Figure
            name="Website events"
            note={web ? `${percent(data.web_events_with_country, web)} with a country` : null}
          >
            {number(web)}
          </Figure>
          <Figure name="Not stored" note="See the reasons below">
            {number(dropped)}
          </Figure>
          <Figure
            name="Storage used"
            note={`${number(data.stored_events)} of at most ${number(data.max_stored_events)} single events`}
          >
            {formatBytes(data.storage_bytes)}
          </Figure>
          <Figure name="Daily totals updated" note="By the scheduled jobs, every few hours">
            {data.totals_updated_at ? formatAgo(data.totals_updated_at) : "Not yet"}
          </Figure>
        </dl>
      </Card>

      {data.cross_checks.map((check) => (
        <Section key={check.web_event} title="How much the browsers report">
          <Reported web={check.web} server={check.server} />
        </Section>
      ))}

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Section title="On the website">
          <Table
            head={["Event", "Times", "Visits"]}
            rows={from("web").map((e) => [
              EVENT_LABEL[e.name] ?? e.name,
              number(e.events),
              number(e.visits),
            ])}
          />
          <Note>A visit is one browser on one day. Days are in UTC.</Note>
        </Section>
        <Section title="Bookings, from the server">
          <Table
            head={["Event", "Times"]}
            rows={from("server").map((e) => [EVENT_LABEL[e.name] ?? e.name, number(e.events)])}
          />
        </Section>
        <Section title="Not stored">
          {data.drops.length ? (
            <Table
              head={["Reason", "Events"]}
              rows={data.drops.map((d) => [
                `${DROP_LABEL[d.reason] ?? d.reason}${d.source === "server" ? " (booking)" : ""}`,
                number(d.events),
              ])}
            />
          ) : (
            <p className="text-sm text-muted-foreground">Everything that arrived was stored.</p>
          )}
        </Section>
        <Section title="Day by day">
          <div className="max-h-96 overflow-y-auto" tabIndex={0} role="group" aria-label="Days">
            <Table
              head={["Day", "Website", "Bookings", "Not stored"]}
              rows={data.days
                .toReversed()
                .map((d) => [
                  formatDate(d.day),
                  number(d.web),
                  number(d.server),
                  number(d.dropped),
                ])}
            />
          </div>
        </Section>
      </div>
    </div>
  );
}

function percent(part: number, whole: number): string {
  return `${Math.round((part / whole) * 100)}%`;
}

/** The server counts every booking request. Browsers can block counting, so they report fewer. */
function Reported({ web, server }: { web: number; server: number }) {
  if (server === 0)
    return (
      <p className="text-sm text-muted-foreground">
        No booking requests in this period, so there is nothing to compare yet.
      </p>
    );
  return (
    <>
      <p>
        The server received {number(server)} booking {server === 1 ? "request" : "requests"}, and
        browsers reported {number(web)} of them
        {web <= server ? ` (${percent(web, server)})` : ""}.
      </p>
      {web < server ? (
        <Note>
          The rest come from browsers that block counting or people who turned it off. The website
          numbers are too low by about as much.
        </Note>
      ) : null}
    </>
  );
}

function Figure({
  name,
  note,
  children,
}: {
  name: string;
  note: string | null;
  children: ReactNode;
}) {
  return (
    <div>
      <dt className="text-sm text-muted-foreground">{name}</dt>
      <dd className="mt-0.5 text-2xl font-bold text-primary">{children}</dd>
      {note ? <dd className="mt-0.5 text-xs text-muted-foreground">{note}</dd> : null}
    </div>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <p className="mt-3 text-sm text-muted-foreground">{children}</p>;
}

/** The first column says what it is, the others are numbers. */
function Table({ head, rows }: { head: string[]; rows: string[][] }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-border text-muted-foreground">
          {head.map((name, i) => (
            <th
              key={name}
              scope="col"
              className={i ? "py-2 pl-3 text-right font-medium" : "py-2 text-left font-medium"}
            >
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="divide-y divide-border">
        {rows.map(([name, ...values]) => (
          <tr key={name}>
            <th scope="row" className="py-2 text-left font-normal">
              {name}
            </th>
            {values.map((value, i) => (
              <td key={i} className="py-2 pl-3 text-right tabular-nums">
                {value}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
