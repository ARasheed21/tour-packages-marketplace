import { useQuery } from "@tanstack/react-query";
import { ChartColumn } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { type Bar, BarChart } from "@/components/charts/BarChart";
import { StepBars } from "@/components/charts/StepBars";
import { Card } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Section } from "@/components/ui/section";
import { Select } from "@/components/ui/select";
import { EmptyState } from "@/components/ui/states";
import { useFilters } from "@/features/admin/use-filters";
import { formatDate, formatPrice } from "@/lib/format";

import {
  type Area,
  type Funnel,
  funnelQuery,
  type Overview,
  overviewQuery,
  type TourReport,
  tourReportQuery,
} from "./api";
import { number, percent, STEP, TOO_FEW } from "./labels";
import { FigureTile, Note, NumberTable, PeriodLinks, Report, ScrollBox } from "./parts";
import { usePeriod } from "./use-period";

/** Visits and requests of one provider's tours, or of all tours for admins. */
export function Insights({
  area,
  tourPath,
  nothing,
}: {
  area: Area;
  tourPath: (id: string) => string;
  /** What to do while there is nothing to show. */
  nothing: ReactNode;
}) {
  const days = usePeriod();
  const overview = useQuery(overviewQuery(area, days));
  const tours = useQuery(tourReportQuery(area, days));
  return (
    <>
      <PeriodLinks />
      <Report query={overview}>
        {(data) =>
          data.figures.every(({ value }) => value === 0) ? (
            <EmptyState icon={<ChartColumn aria-hidden />} title="No visits in this period">
              {nothing}
            </EmptyState>
          ) : (
            <div className="grid grid-cols-1 gap-6">
              <Figures data={data} days={days} />
              <OverTime data={data} />
              <HowFar area={area} days={days} tours={tours.data} />
              <Section title="Tour by tour">
                <Report query={tours}>
                  {(report) => <Tours report={report} tourPath={tourPath} />}
                </Report>
              </Section>
              <AboutTheNumbers since={data.counting_since} from={data.first_day} />
            </div>
          )
        }
      </Report>
    </>
  );
}

function Figures({ data, days }: { data: Overview; days: number }) {
  const figure = (name: string) => data.figures.find((f) => f.name === name);
  const before = (previous: string | null | undefined) =>
    previous == null ? null : `${previous} in the ${days} days before`;
  const count = (name: string, title: string, more?: string) => {
    const { value = 0, previous = null } = figure(name) ?? {};
    const compared = before(previous === null ? null : number(previous));
    return (
      <FigureTile name={title} note={[more, compared].filter(Boolean).join(" · ") || null}>
        {number(value)}
      </FigureTile>
    );
  };
  const views = figure("views")?.value ?? 0;
  const [first, ...others] = data.value;
  return (
    <Card className="p-5 sm:p-6">
      <dl className="grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {count("visits", "Visits", `${number(views)} tour ${views === 1 ? "view" : "views"}`)}
        {count("requests", "Booking requests")}
        {count("accepted", "Accepted")}
        <FigureTile
          name="Value of requests"
          note={
            first
              ? before(first.previous === null ? null : formatPrice(first.previous, first.currency))
              : null
          }
        >
          {first ? formatPrice(first.amount, first.currency) : "None"}
          {others.map(({ currency, amount }) => (
            <span key={currency} className="block text-base">
              {formatPrice(amount, currency)}
            </span>
          ))}
        </FigureTile>
      </dl>
    </Card>
  );
}

function shortDay(day: string): string {
  return new Date(day).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

function OverTime({ data }: { data: Overview }) {
  const weekly = data.by === "week";
  const when = (start: string) =>
    weekly ? `in the week from ${shortDay(start)}` : `on ${formatDate(start)}`;
  const bars = (name: string): Bar[] =>
    data.series.map(({ start, values }) => ({
      id: start,
      short: shortDay(start),
      long: when(start),
      value: values[name] ?? 0,
    }));
  return (
    <Section title={weekly ? "Week by week" : "Day by day"}>
      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
        <BarChart title="Visits" bars={bars("visits")} />
        <BarChart title="Booking requests" bars={bars("requests")} />
      </div>
      <details className="mt-5">
        <summary className="w-fit cursor-pointer rounded-control text-sm font-semibold text-primary underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2">
          Show as a table
        </summary>
        <div className="mt-3">
          <ScrollBox label={weekly ? "Weeks" : "Days"}>
            <NumberTable
              head={[weekly ? "Week from" : "Day", "Visits", "Views", "Requests", "Accepted"]}
              rows={data.series.toReversed().map(({ start, values }) => ({
                id: start,
                name: formatDate(start),
                values: ["visits", "views", "requests", "accepted"].map((name) =>
                  number(values[name] ?? 0),
                ),
              }))}
            />
          </ScrollBox>
        </div>
      </details>
    </Section>
  );
}

/** How many visits got to each step. For all tours, or the one in the address. */
function HowFar({
  area,
  days,
  tours,
}: {
  area: Area;
  days: number;
  tours: TourReport | undefined;
}) {
  const { id, change } = useFilters();
  const tour = id("tour");
  const funnel = useQuery(funnelQuery(area, days, tour));
  const listed = tours?.items.filter(({ label }) => label !== null) ?? [];
  return (
    <Section title="How far visits get">
      <div className="mb-5 max-w-md">
        <Label htmlFor="insights-tour">Tour</Label>
        <Select
          id="insights-tour"
          className="mt-1.5"
          value={tour ?? ""}
          onChange={(event) => change({ tour: event.target.value || null })}
        >
          <option value="">All tours</option>
          {/* From an address, or with nothing in this period. */}
          {tour && !listed.some((t) => t.subject_id === tour) ? (
            <option value={tour}>The chosen tour</option>
          ) : null}
          {listed.map(({ subject_id, label }) => (
            <option key={subject_id} value={subject_id}>
              {label}
            </option>
          ))}
        </Select>
      </div>
      <Report query={funnel}>{(data) => <Steps funnel={data} />}</Report>
    </Section>
  );
}

function Steps({ funnel: { steps } }: { funnel: Funnel }) {
  const enough = steps[0]?.share !== null;
  return (
    <>
      <StepBars
        steps={steps.map(({ event, visits, share }) => ({
          id: event,
          name: STEP[event]?.name ?? event,
          note: STEP[event]?.note,
          value: visits,
          detail: percent(share) ?? undefined,
        }))}
      />
      <Note>
        {enough
          ? "Visits that reached each step, and their share of those that looked at a tour. "
          : `${TOO_FEW} for percentages: they start at 20. `}
        Someone who looks today and books tomorrow counts as two visits.
      </Note>
    </>
  );
}

function Tours({ report, tourPath }: { report: TourReport; tourPath: (id: string) => string }) {
  if (report.items.length === 0)
    return <p className="text-sm text-muted-foreground">No tour was looked at in this period.</p>;
  const at = (row: TourReport["items"][number], event: string) =>
    row.steps.find((step) => step.event === event);
  return (
    <>
      <ScrollBox label="Tours">
        <div className="min-w-2xl">
          <NumberTable
            head={[
              "Tour",
              "Visits",
              "Opened the form",
              "Sent a request",
              "Sent, of visits",
              "Requests received",
              "Value",
            ]}
            rows={report.items.map((row) => ({
              id: row.subject_id,
              name:
                row.label === null ? (
                  <span className="text-muted-foreground">Removed tour</span>
                ) : (
                  <Link
                    to={tourPath(row.subject_id)}
                    className="rounded-control font-medium wrap-anywhere text-primary underline-offset-4 hover:underline"
                  >
                    {row.label}
                  </Link>
                ),
              values: [
                number(at(row, "tour_viewed")?.visits ?? 0),
                number(at(row, "booking_form_opened")?.visits ?? 0),
                number(at(row, "booking_sent")?.visits ?? 0),
                percent(at(row, "booking_sent")?.share ?? null) ?? TOO_FEW,
                number(row.figures.requests ?? 0),
                row.value.map((m) => formatPrice(m.amount, m.currency)).join(", ") || "None",
              ],
            }))}
          />
        </div>
      </ScrollBox>
      {report.total > report.items.length ? (
        <Note>
          The {number(report.items.length)} most visited of {number(report.total)} tours.
        </Note>
      ) : null}
    </>
  );
}

function AboutTheNumbers({ since, from }: { since: string | null; from: string }) {
  return (
    <Section title="About these numbers">
      <ul className="grid list-disc gap-1.5 pl-5 text-sm text-muted-foreground">
        {since && since > from ? <li>Counting began on {formatDate(since)}.</li> : null}
        <li>A visit is one browser on one day. Days are in UTC, and today isn&apos;t over yet.</li>
        <li>
          Some visitors block counting, so the real number of visits is a little higher. Requests
          received are counted by our server and are complete.
        </li>
        <li>
          The value is what the requests add up to, also those that were declined or cancelled. It
          is not income.
        </li>
      </ul>
    </Section>
  );
}
