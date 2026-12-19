import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type SubmitEvent, useEffect, useRef, useState } from "react";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { LoadOne } from "@/components/ui/load-one";
import { Switch } from "@/components/ui/switch";
import { stopLoading } from "@/lib/query";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type Category, INBOX, type Preference, preferencesQuery, savePreferences } from "./api";

/** Each kind of notification, with what belongs to it. */
const KINDS: Record<Category, readonly [label: string, hint: string]> = {
  account: ["Your account", "Decisions about your account or your business."],
  bookings: ["Bookings", "New requests, answers, cancellations and completed trips."],
  tours: ["Tours", "Whether a tour you sent for review goes live."],
  reviews: ["Reviews", "What travelers write about your tours."],
  reminders: ["Reminders", "Trips that start tomorrow, and trips you can review."],
  announcements: ["Announcements", "News from the platform."],
};

export function PreferencesPage() {
  useDocumentTitle("Email settings");
  return (
    <>
      <div className="mx-auto -mb-6 max-w-page px-4 pt-6 sm:px-6">
        <BackLink to={INBOX}>Notifications</BackLink>
      </div>
      <DashboardShell
        title="Email settings"
        description="Choose what we also send you by email. Everything is always in your notifications on this site."
      >
        <LoadOne query={useQuery(preferencesQuery)} what="settings" gone={null}>
          {({ items }) => <PreferencesForm preferences={items} />}
        </LoadOne>
      </DashboardShell>
    </>
  );
}

function PreferencesForm({ preferences }: { preferences: Preference[] }) {
  const queryClient = useQueryClient();
  // Only what differs from the saved choices, so what was chosen stays when they load again.
  const [changes, setChanges] = useState<Partial<Record<Category, boolean>>>({});
  const [state, setState] = useState<{ saving?: boolean; saved?: boolean; problem?: string }>({});
  const changed = preferences.flatMap(({ category, email, locked }) => {
    const wanted = changes[category];
    return locked || wanted === undefined || wanted === email ? [] : [{ category, email: wanted }];
  });
  const dirty = changed.length > 0;

  // The button is off once everything is saved, and would drop the keyboard focus.
  const done = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (state.saved) done.current?.focus();
  }, [state.saved]);

  const onSubmit = async (event: SubmitEvent) => {
    event.preventDefault();
    setState({ saving: true });
    try {
      const saved = await savePreferences(changed);
      stopLoading(queryClient, preferencesQuery.queryKey);
      queryClient.setQueryData(preferencesQuery.queryKey, saved);
      setChanges({});
      setState({ saved: true });
    } catch (error) {
      setState({ problem: errorMessage(error) });
    }
  };

  return (
    <Card className="max-w-2xl p-5 sm:p-6">
      <LeaveGuard when={dirty} />
      <form onSubmit={(event) => void onSubmit(event)}>
        <fieldset disabled={state.saving} className="divide-y divide-border">
          <legend className="sr-only">Send me emails about</legend>
          {preferences.map(({ category, email, locked }) => {
            const [label, hint] = KINDS[category];
            const id = `email-${category}`;
            return (
              <div
                key={category}
                className="flex items-center justify-between gap-4 py-4 first-of-type:pt-0"
              >
                <div className="min-w-0 text-sm">
                  <label htmlFor={id} className="font-medium">
                    {label}
                  </label>
                  <p id={`${id}-hint`} className="mt-0.5 text-xs text-muted-foreground">
                    {locked ? <strong className="font-semibold">Always on. </strong> : null}
                    {hint}
                  </p>
                </div>
                <Switch
                  id={id}
                  aria-describedby={`${id}-hint`}
                  checked={locked ? email : (changes[category] ?? email)}
                  disabled={locked}
                  onChange={(event) => {
                    setChanges({ ...changes, [category]: event.target.checked });
                    setState({});
                  }}
                />
              </div>
            );
          })}
        </fieldset>
        <div className="mt-4 grid gap-4">
          {state.problem ? <Alert tone="danger">{state.problem}</Alert> : null}
          {state.saved ? (
            <Alert ref={done} tabIndex={-1} tone="success">
              Your choices are saved.
            </Alert>
          ) : null}
          <div>
            <Button type="submit" loading={state.saving} disabled={!dirty}>
              Save changes
            </Button>
          </div>
        </div>
      </form>
    </Card>
  );
}
