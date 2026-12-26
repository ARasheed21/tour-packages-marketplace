import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { ListPanel } from "@/components/ui/list-panel";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type AuditEvent, auditQuery, userQuery } from "../api";
import { AdminList } from "../components/AdminList";
import { DayRange, FilterBar, NarrowedTo, SelectFilter } from "../components/Filters";
import { TextLink } from "../components/OnePage";
import { listPath } from "../paths";
import { useFilters } from "../use-filters";
import { ENTITIES, eventLines, eventLink, eventTitle } from "./describe";
import { IntegrityCheck } from "./IntegrityCheck";

/** Who did it, as the API calls them. */
const DONE_BY = [
  ["user", "People"],
  ["system", "The system"],
] as const;

const TYPES = ENTITIES.map(([type]) => type);

/** The first moment of a day where the admin is, or the last one. */
function moment(day: string | null, time: "00:00:00.000" | "23:59:59.999"): string | null {
  return day && new Date(`${day}T${time}`).toISOString();
}

export function AuditLogPage() {
  useDocumentTitle("Audit log");
  const { pathWith, oneOf, id, day } = useFilters();
  const type = oneOf("type", TYPES);
  const entity = id("entity");
  const actor = id("actor");
  const by = oneOf(
    "by",
    DONE_BY.map(([value]) => value),
  );
  const from = day("from");
  const to = day("to");
  const filter = {
    type,
    entity,
    actor,
    // One person is never the system.
    by: actor ? null : by,
    from: moment(from, "00:00:00.000"),
    to: moment(to, "23:59:59.999"),
  };
  return (
    <DashboardShell
      title="Audit log"
      description="Who changed what, newest first. Nobody can change these entries. Old ones are removed."
    >
      <IntegrityCheck />
      {actor ? <ByPerson id={actor} all={pathWith({ actor: null })} /> : null}
      {entity ? (
        <NarrowedTo to={pathWith({ entity: null, type: null })}>
          {`History of one ${type ?? "thing"}`}
        </NarrowedTo>
      ) : null}
      <ListPanel>
        <FilterBar>
          {/* One thing is always of the same kind. */}
          {entity ? null : (
            <SelectFilter name="type" label="About" value={type} options={ENTITIES} />
          )}
          {actor ? null : (
            <SelectFilter name="by" label="Done by" value={by} options={DONE_BY} all="Anyone" />
          )}
          <DayRange labels={["From", "To"]} from={from} to={to} />
        </FilterBar>
        <AdminList
          query={useInfiniteQuery(auditQuery(filter))}
          what={["entry", "entries"]}
          narrowed={Object.values(filter).some(Boolean)}
          all={listPath("audit-log")}
          none="Every decision and change is written down here."
        >
          {(event) => <EventRow event={event} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

function ByPerson({ id, all }: { id: string; all: string }) {
  const { data } = useQuery(userQuery(id));
  return <NarrowedTo to={all}>{`What ${data?.name ?? "one person"} did`}</NarrowedTo>;
}

function EventRow({ event }: { event: AuditEvent }) {
  const link = eventLink(event);
  const lines = eventLines(event);
  return (
    <article className="px-4 py-3.5 text-sm sm:px-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5">
        <h2 className="text-base font-semibold wrap-anywhere">{eventTitle(event)}</h2>
        <time dateTime={event.created_at} className="text-muted-foreground">
          {formatMoment(event.created_at)}
        </time>
      </div>
      {lines.length ? (
        <ul className="mt-1.5 grid max-w-prose gap-1 wrap-anywhere whitespace-pre-line">
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      ) : null}
      <div className="mt-2 flex flex-wrap items-start gap-x-5 gap-y-1">
        {link ? <TextLink to={link[0]}>{link[1]}</TextLink> : null}
        <details className="min-w-0 flex-1 basis-40 text-muted-foreground">
          <summary className="cursor-pointer rounded-control focus-visible:outline-2">
            Technical details
          </summary>
          <dl className="mt-2 grid gap-x-4 gap-y-1 text-xs wrap-anywhere sm:grid-cols-[6rem_1fr]">
            {technical(event).map(([name, value]) => (
              <div key={name} className="contents">
                <dt className="font-medium">{name}</dt>
                <dd className="min-w-0 whitespace-pre-wrap">{value}</dd>
              </div>
            ))}
          </dl>
        </details>
      </div>
    </article>
  );
}

function technical(event: AuditEvent): [string, string][] {
  const rows: [string, string | null | undefined][] = [
    ["Entry", `#${event.seq}`],
    ["Action", event.action],
    ["Person", event.actor?.email],
    ["Id", event.entity_id],
    ["IP address", event.ip_address],
    ["Request", event.request_id],
    ["Data", event.metadata && JSON.stringify(event.metadata, null, 1)],
  ];
  return rows.filter((row): row is [string, string] => Boolean(row[1]));
}
