import { useQuery } from "@tanstack/react-query";

import { Card } from "@/components/ui/card";
import { Section } from "@/components/ui/section";
import { type Demand as DemandReport, demandQuery } from "@/features/insights/api";
import { DEMAND, number, percent, REFUSAL } from "@/features/insights/labels";
import { FigureTile, Note, NumberTable, Report, ScrollBox } from "@/features/insights/parts";
import { usePeriod } from "@/features/insights/use-period";

/** What people look for, what they don't find, and which requests were refused. */
export function Demand() {
  const demand = useQuery(demandQuery(usePeriod()));
  return <Report query={demand}>{(data) => <Lists data={data} />}</Report>;
}

function Lists({ data }: { data: DemandReport }) {
  const refused = data.refusals.reduce((sum, { events }) => sum + events, 0);
  return (
    <div className="grid grid-cols-1 gap-6">
      <Card className="p-5 sm:p-6">
        <dl className="grid gap-5 sm:grid-cols-3">
          <FigureTile name="Tour lists and searches shown">{number(data.searches)}</FigureTile>
          <FigureTile
            name="Found nothing"
            note={data.searches ? `${percent(data.empty / data.searches) ?? ""} of them` : null}
          >
            {number(data.empty)}
          </FigureTile>
          <FigureTile name="Requests refused" note="See the reasons below">
            {number(refused)}
          </FigureTile>
        </dl>
      </Card>
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
        {data.lists.map(({ dimension, groups, total }) => {
          const words = DEMAND[dimension];
          const title = words?.title ?? dimension;
          return (
            <Section key={dimension} title={title}>
              {groups.length ? (
                <ScrollBox label={title}>
                  <NumberTable
                    head={["Name", "Times", "Found nothing"]}
                    rows={groups.map(({ value, searches, empty }) => ({
                      id: value ?? "none",
                      name: value === null ? words?.none : (words?.name(value) ?? value),
                      values: [number(searches), number(empty)],
                    }))}
                  />
                </ScrollBox>
              ) : (
                <p className="text-sm text-muted-foreground">Nobody searched in this period.</p>
              )}
              {total > groups.length ? (
                <Note>
                  The first {number(groups.length)} of {number(total)}.
                </Note>
              ) : null}
            </Section>
          );
        })}
        <Section title="Why requests were refused">
          {data.refusals.length ? (
            <NumberTable
              head={["Reason", "Times"]}
              rows={data.refusals.map(({ reason, events }) => ({
                id: reason,
                name: REFUSAL[reason] ?? reason,
                values: [number(events)],
              }))}
            />
          ) : (
            <p className="text-sm text-muted-foreground">No request was refused.</p>
          )}
        </Section>
      </div>
      <Note>
        This counts how often a list was shown. The words people type are never stored, so a search
        by name only shows up as a search.
      </Note>
    </div>
  );
}
