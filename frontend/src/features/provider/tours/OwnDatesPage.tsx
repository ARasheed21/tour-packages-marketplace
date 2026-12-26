import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Panel, PanelRows } from "@/components/ui/panel";
import { LoadError, Skeleton } from "@/components/ui/states";
import { zoneCity } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import { ownDatesQuery, type OwnTour, suggestionsQuery } from "../api";
import { ownTourPath } from "../paths";
import { useCanSell } from "../use-profile";
import { AddDate } from "./AddDate";
import { DateRow } from "./DateRow";
import { LowestPrice } from "./LowestPrice";
import { OwnTourFrame } from "./OwnTour";
import { datesLocked } from "./status";

/** For how many dates the API makes suggestions (MAX_DATES in modules/pricing/service.py). */
const MOST_SUGGESTIONS = 100;

/* How a date is a line of a table where there is room. */
const PLAIN =
  "@4xl:grid-cols-[minmax(0,1.4fr)_5rem_minmax(0,1.6fr)_minmax(0,1.4fr)_7rem] @4xl:[&>div:nth-child(5)]:hidden";
const WITH_SUGGESTIONS =
  "@4xl:grid-cols-[minmax(0,1.2fr)_4.5rem_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1.6fr)_7rem]";

export function OwnDatesPage() {
  return <OwnTourFrame>{(tour) => <Dates tour={tour} />}</OwnTourFrame>;
}

function Dates({ tour }: { tour: OwnTour }) {
  useDocumentTitle(`Dates of ${tour.title}`);
  const canSell = useCanSell();
  const [adding, setAdding] = useState(false);
  const form = useRef<HTMLDivElement>(null);
  const opener = useRef<HTMLButtonElement>(null);
  const editable = canSell && !datesLocked(tour);
  const query = useQuery(ownDatesQuery(tour.id));
  // Beside the dates, which never wait for it.
  const suggesting = editable && tour.status === "published";
  const suggestions = useQuery({ ...suggestionsQuery(tour.id), enabled: suggesting });
  const suggested = suggesting && suggestions.data?.enabled ? suggestions.data : null;

  if (query.isPending) {
    return (
      <div role="status">
        <span className="sr-only">Loading the dates</span>
        <Skeleton className="h-64 rounded-card" />
      </div>
    );
  }
  if (query.isLoadingError) {
    return (
      <LoadError
        title="The dates didn't load"
        error={query.error}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    );
  }
  // A date counts as past once it has started, on the tour's own clock.
  const now = new Date();
  const coming = query.data.filter(({ starts_at }) => new Date(starts_at) > now);
  const past = query.data.filter(({ starts_at }) => new Date(starts_at) <= now).reverse();
  const addable = editable && Boolean(tour.time_zone);
  // Without any date to come, the form is the next thing to do.
  const showForm = addable && (adding || coming.length === 0);
  const columns = suggested ? WITH_SUGGESTIONS : PLAIN;
  return (
    <div className="grid gap-6">
      {editable && !tour.time_zone ? (
        <Alert>
          <p>
            Choose where the tour happens before you add dates, so travelers see the right start
            time.{" "}
            <Link to={ownTourPath(tour.id)} className="font-semibold text-primary underline">
              Choose a time zone
            </Link>
          </p>
        </Alert>
      ) : null}
      {canSell && datesLocked(tour) ? (
        <Alert>The dates of this tour can't be changed any more.</Alert>
      ) : null}
      {showForm ? (
        <div ref={form}>
          <AddDate
            tour={tour}
            dates={query.data}
            // The first date would close the form, which says that it is added.
            onAdded={() => setAdding(true)}
            onDone={
              coming.length
                ? () => {
                    setAdding(false);
                    opener.current?.focus();
                  }
                : undefined
            }
          />
        </div>
      ) : null}
      <Panel
        title="Coming dates"
        action={
          addable && coming.length ? (
            <Button
              ref={opener}
              type="button"
              size="sm"
              aria-expanded={showForm}
              onClick={() => {
                setAdding(true);
                if (showForm) form.current?.querySelector("input")?.focus();
              }}
            >
              <Plus aria-hidden />
              Add a date
            </Button>
          ) : null
        }
      >
        <div className="grid gap-1 px-4 pb-4 text-sm text-muted-foreground empty:hidden sm:px-5">
          {tour.status === "published" ? null : (
            <p>Travelers see these dates once the tour is live.</p>
          )}
          {tour.time_zone ? (
            <p>Start times are {zoneCity(tour.time_zone)} time, where the tour happens.</p>
          ) : null}
          {coming.length && suggested ? (
            <div>
              <p>
                Suggestions use your bookings and the public prices of similar tours. You decide.
                {suggested.items.length >= MOST_SUGGESTIONS
                  ? ` They cover the next ${MOST_SUGGESTIONS} dates.`
                  : null}
              </p>
              <LowestPrice tour={tour} lowest={suggested.lowest_price} />
            </div>
          ) : null}
          {coming.length && suggesting && suggestions.isLoadingError ? (
            <p>
              The price suggestions didn't load.{" "}
              <Button
                type="button"
                variant="link"
                aria-busy={suggestions.isFetching || undefined}
                onClick={() => void suggestions.refetch()}
              >
                Try again
              </Button>
            </p>
          ) : null}
          {coming.length ? null : (
            <p>No dates yet. Travelers can only book a tour that has an open date.</p>
          )}
        </div>
        {coming.length ? (
          <PanelRows>
            {coming.map((date) => (
              <DateRow
                key={date.id}
                tour={tour}
                date={date}
                editable={editable}
                columns={columns}
                suggestion={suggested?.items.find((item) => item.tour_date_id === date.id)}
              />
            ))}
          </PanelRows>
        ) : null}
      </Panel>
      {past.length ? (
        <details className="rounded-card border border-border bg-surface shadow-card">
          <summary className="cursor-pointer rounded-card px-4 py-4 font-medium text-primary sm:px-5">
            Past dates ({past.length})
          </summary>
          <PanelRows>
            {past.map((date) => (
              <DateRow key={date.id} tour={tour} date={date} editable={false} columns={PLAIN} />
            ))}
          </PanelRows>
        </details>
      ) : null}
    </div>
  );
}
