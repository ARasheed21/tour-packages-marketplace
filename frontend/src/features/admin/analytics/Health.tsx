import { useQuery } from "@tanstack/react-query";

import { Alert } from "@/components/ui/alert";
import { Card } from "@/components/ui/card";
import { Section } from "@/components/ui/section";
import { number } from "@/features/insights/labels";
import { FigureTile, Note, NumberTable, Report, ScrollBox } from "@/features/insights/parts";
import { usePeriod } from "@/features/insights/use-period";
import { formatAgo, formatDate } from "@/lib/format";

import { type AnalyticsHealth, analyticsHealthQuery } from "../api";
import { formatBytes } from "../media/labels";
import { DROP_LABEL, EVENT_LABEL } from "./labels";

/** Whether counting works. What the numbers say about tours is in the other tabs. */
export function Health() {
  const health = useQuery(analyticsHealthQuery(usePeriod()));
  return <Report query={health}>{(data) => <Counting data={data} />}</Report>;
}

function Counting({ data }: { data: AnalyticsHealth }) {
  const from = (source: "web" | "server") => data.events.filter((e) => e.source === source);
  const web = from("web").reduce((sum, e) => sum + e.events, 0);
  const dropped = data.drops.reduce((sum, d) => sum + d.events, 0);
  return (
    <div className="grid grid-cols-1 gap-6">
      {data.collecting ? null : (
        <Alert tone="danger">
          Counting is switched off on the server (the setting ANALYTICS), so nothing new is counted.
        </Alert>
      )}
      <Card className="p-5 sm:p-6">
        <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          <FigureTile
            name="Website events"
            note={web ? `${share(data.web_events_with_country, web)} with a country` : null}
          >
            {number(web)}
          </FigureTile>
          <FigureTile name="Not stored" note="See the reasons below">
            {number(dropped)}
          </FigureTile>
          <FigureTile
            name="Storage used"
            note={`${number(data.stored_events)} of at most ${number(data.max_stored_events)} single events`}
          >
            {formatBytes(data.storage_bytes)}
          </FigureTile>
          <FigureTile name="Daily totals updated" note="By the scheduled jobs, every few hours">
            {data.totals_updated_at ? formatAgo(data.totals_updated_at) : "Not yet"}
          </FigureTile>
        </dl>
      </Card>

      {data.cross_checks.map((check) => (
        <Section key={check.web_event} title="How much the browsers report">
          <Reported web={check.web} server={check.server} />
        </Section>
      ))}

      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        <Section title="On the website">
          <NumberTable
            head={["Event", "Times", "Visits"]}
            rows={from("web").map((e) => ({
              name: EVENT_LABEL[e.name] ?? e.name,
              values: [number(e.events), number(e.visits)],
            }))}
          />
          <Note>A visit is one browser on one day. Days are in UTC.</Note>
        </Section>
        <Section title="Bookings, from the server">
          <NumberTable
            head={["Event", "Times"]}
            rows={from("server").map((e) => ({
              name: EVENT_LABEL[e.name] ?? e.name,
              values: [number(e.events)],
            }))}
          />
        </Section>
        <Section title="Not stored">
          {data.drops.length ? (
            <NumberTable
              head={["Reason", "Events"]}
              rows={data.drops.map((d) => ({
                name: `${DROP_LABEL[d.reason] ?? d.reason}${d.source === "server" ? " (booking)" : ""}`,
                values: [number(d.events)],
              }))}
            />
          ) : (
            <p className="text-sm text-muted-foreground">Everything that arrived was stored.</p>
          )}
        </Section>
        <Section title="Day by day">
          <ScrollBox label="Days">
            <NumberTable
              head={["Day", "Website", "Bookings", "Not stored"]}
              rows={data.days.toReversed().map((d) => ({
                id: d.day,
                name: formatDate(d.day),
                values: [number(d.web), number(d.server), number(d.dropped)],
              }))}
            />
          </ScrollBox>
        </Section>
      </div>
    </div>
  );
}

function share(part: number, whole: number): string {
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
        {web <= server ? ` (${share(web, server)})` : ""}.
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
