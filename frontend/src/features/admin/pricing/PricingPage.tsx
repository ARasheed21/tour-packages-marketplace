import { useQuery } from "@tanstack/react-query";

import { Card } from "@/components/ui/card";
import { FilterLinks } from "@/components/ui/filter-links";
import { Section } from "@/components/ui/section";
import { number, percent } from "@/features/insights/labels";
import { FigureTile, Note, NumberTable, Report, ScrollBox } from "@/features/insights/parts";
import { DISMISS_REASON } from "@/features/provider/tours/dismiss-reasons";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type PricingReport, pricingReportQuery } from "../api";
import { useFilters } from "../use-filters";
import { ANSWER, perDay, REASON } from "./labels";

// Longer than for visits: what happened after an answer takes 14 days to know.
const PERIODS = ["30", "90", "365"] as const;
const DEFAULT = "90";

/** What providers did with the suggested prices, and what happened next. */
export function PricingPage() {
  useDocumentTitle("Pricing");
  const { oneOf, pathWith } = useFilters();
  const period = oneOf("days", PERIODS) ?? DEFAULT;
  const report = useQuery(pricingReportQuery(Number(period)));
  return (
    <DashboardShell
      title="Pricing"
      description="What providers did with the suggested prices, and the bookings before and after."
    >
      <FilterLinks
        label="Period"
        links={PERIODS.map((days) => ({
          to: pathWith({ days: days === DEFAULT ? null : days }),
          text: `${days} days`,
          current: days === period,
        }))}
      />
      <Report query={report}>{(data) => <Results data={data} />}</Report>
    </DashboardShell>
  );
}

function Results({ data }: { data: PricingReport }) {
  const { counts, reasons, dismiss_reasons: refusals } = data;
  const total = counts.open + counts.used + counts.dismissed + counts.expired;
  if (!total)
    return (
      <Card className="p-5 text-muted-foreground sm:p-6">
        No prices were suggested in this period. Providers get suggestions when they open the dates
        of a live tour.
      </Card>
    );
  return (
    <div className="grid grid-cols-1 gap-6">
      <Card className="p-5 sm:p-6">
        <dl className="grid grid-cols-2 gap-5 xl:grid-cols-4">
          <FigureTile name="Used">{number(counts.used)}</FigureTile>
          <FigureTile name="Dismissed">{number(counts.dismissed)}</FigureTile>
          <FigureTile name="Open" note="Waiting for an answer">
            {number(counts.open)}
          </FigureTile>
          <FigureTile name="Ended" note="Not answered in time, or replaced by a newer one">
            {number(counts.expired)}
          </FigureTile>
        </dl>
      </Card>

      <BeforeAndAfter data={data} />

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
        <Section title="Why prices were suggested">
          <ScrollBox label="Why prices were suggested">
            <NumberTable
              head={["Reason", "Used", "Dismissed", "Open", "Ended"]}
              rows={reasons.map(({ code, used, dismissed, open, expired }) => ({
                id: code,
                name: REASON[code] ?? code,
                values: [used, dismissed, open, expired].map(number),
              }))}
            />
          </ScrollBox>
          <Note>A suggestion with two reasons counts under both.</Note>
        </Section>
        <Section title="Why they were dismissed">
          {refusals.length ? (
            <NumberTable
              head={["Answer", "Times"]}
              rows={refusals.map(({ reason, suggestions }) => ({
                id: reason ?? "none",
                name: reason ? DISMISS_REASON[reason] : "No answer",
                values: [number(suggestions)],
              }))}
            />
          ) : (
            <p className="text-sm text-muted-foreground">No suggestion was dismissed.</p>
          )}
        </Section>
      </div>
    </div>
  );
}

const TITLE = "Before and after the answer";

function BeforeAndAfter({ data: { results, min_results: enough } }: { data: PricingReport }) {
  const average = (value: number | null, known: number, show: (value: number) => string | null) => {
    if (value !== null) return show(value);
    return known < enough ? "Too few" : "Not known";
  };
  return (
    <Section title={TITLE}>
      <p className="mb-3 max-w-prose font-medium">
        This shows what happened next, not what the suggestion caused.
      </p>
      <ScrollBox label={TITLE}>
        <NumberTable
          head={[
            "Answer",
            "Bookings per day, before",
            "Bookings per day, after",
            "Suggestions",
            "Past dates",
            "Places sold",
          ]}
          rows={results.map((row) => ({
            id: `${row.answer}-${row.direction}`,
            name: ANSWER[row.answer][row.direction],
            values: [
              average(row.bookings_per_day_before, row.suggestions, perDay),
              average(row.bookings_per_day_after, row.suggestions, perDay),
              number(row.suggestions),
              number(row.past_dates),
              average(row.share_sold, row.past_dates, percent),
            ],
          }))}
        />
      </ScrollBox>
      <Note>
        Accepted bookings for one date in one day, in the 14 days before and after the answer. A
        suggestion is counted here once its 14 days are over or its date has started. A date that
        sells out gets no more bookings, so the number after can fall even when it sold well.
      </Note>
      <Note>
        Past dates are those that have started, and places sold says how full they were. Averages
        need at least {number(enough)} suggestions, and places sold at least {number(enough)} past
        dates.
      </Note>
    </Section>
  );
}
