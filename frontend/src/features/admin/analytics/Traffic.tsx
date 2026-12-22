import { useQuery } from "@tanstack/react-query";

import { Section } from "@/components/ui/section";
import { type Traffic as TrafficReport, trafficQuery } from "@/features/insights/api";
import { DIMENSION, number, percent, TOO_FEW } from "@/features/insights/labels";
import { Note, NumberTable, Report } from "@/features/insights/parts";
import { usePeriod } from "@/features/insights/use-period";

/** Where visits come from, and how many of them end in a request. */
export function Traffic() {
  const traffic = useQuery(trafficQuery(usePeriod()));
  return (
    <Report query={traffic}>
      {(data) => (
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
          {data.dimensions.map((list) => (
            <Section
              key={list.dimension}
              title={DIMENSION[list.dimension]?.title ?? list.dimension}
            >
              <Groups list={list} />
            </Section>
          ))}
        </div>
      )}
    </Report>
  );
}

function Groups({ list }: { list: TrafficReport["dimensions"][number] }) {
  const small = list.small_groups;
  const rows = list.groups.map(({ value, visits, share }) => ({
    id: value ?? "unknown",
    name: value === null ? "Not known" : (DIMENSION[list.dimension]?.name(value) ?? value),
    values: [
      number(visits.page_opened ?? 0),
      number(visits.booking_sent ?? 0),
      percent(share) ?? TOO_FEW,
    ],
  }));
  if (small)
    rows.push({
      id: "small",
      name: "Groups with fewer than 5 visits",
      values: [number(small.page_opened ?? 0), number(small.booking_sent ?? 0), ""],
    });
  if (rows.length === 0)
    return <p className="text-sm text-muted-foreground">No visits in this period.</p>;
  return (
    <>
      <NumberTable head={["From", "Visits", "Sent a request", "Share"]} rows={rows} />
      {small ? <Note>Small groups are not named, so that nobody can be recognized.</Note> : null}
    </>
  );
}
