import { useQuery } from "@tanstack/react-query";

import { Card } from "@/components/ui/card";
import { Section } from "@/components/ui/section";
import { number, percent } from "@/features/insights/labels";
import {
  FigureTile,
  Note,
  NumberTable,
  PeriodLinks,
  Report,
  ScrollBox,
} from "@/features/insights/parts";
import { usePeriod } from "@/features/insights/use-period";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type SearchReport, searchReportQuery } from "../api";

const NOT_FOUND = "Searches that found nothing";

/** What visitors typed and did not find: ideas for tours that are missing. */
export function SearchPage() {
  useDocumentTitle("Search");
  const report = useQuery(searchReportQuery(usePeriod()));
  return (
    <DashboardShell
      title="Search"
      description="How often visitors searched with their own words, and what they did not find."
    >
      <PeriodLinks />
      <Report query={report}>{(data) => <Results data={data} />}</Report>
    </DashboardShell>
  );
}

function Results({ data }: { data: SearchReport }) {
  const share = (part: number) => (data.searches ? percent(part / data.searches) : "None yet");
  return (
    <div className="grid grid-cols-1 gap-6">
      <Card className="p-5 sm:p-6">
        <dl className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
          <FigureTile name="Searches">{number(data.searches)}</FigureTile>
          <FigureTile name="Found nothing" note="Or only the closest tours">
            {share(data.found_nothing)}
          </FigureTile>
          <FigureTile name="Without the AI" note="It was slow, off, or its allowance was used up">
            {share(data.without_ai)}
          </FigureTile>
          <FigureTile
            name="AI units used today"
            note={`of ${number(data.neurons_per_day)} free ones. The day starts at 00:00 UTC`}
          >
            {number(Math.round(data.neurons_today))}
          </FigureTile>
        </dl>
      </Card>
      <Section title={NOT_FOUND}>
        {data.not_found.length ? (
          <ScrollBox label={NOT_FOUND}>
            <NumberTable
              head={["What was typed", "Times"]}
              rows={data.not_found.map(({ sentence, searches }) => ({
                id: sentence,
                name: (
                  <span dir="auto" className="block wrap-anywhere">
                    {sentence}
                  </span>
                ),
                values: [number(searches)],
              }))}
            />
          </ScrollBox>
        ) : (
          <p className="text-sm text-muted-foreground">No sentence to show for this period.</p>
        )}
        <Note>
          The 20 most frequent ones. Times count from when it was first typed. Sentences are kept
          for 30 days, without who typed them. Those that needed no AI, were typed beside chosen
          filters, or have an email address or phone number in them are not listed.
        </Note>
      </Section>
    </div>
  );
}
