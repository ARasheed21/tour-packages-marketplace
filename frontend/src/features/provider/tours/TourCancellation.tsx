import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Quote, Section } from "@/components/ui/section";
import { Select } from "@/components/ui/select";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";
import type { CancellationTerms as Terms } from "@/features/cancellation/terms";

import { choosePolicy, keepTour, type OwnTour, policiesQuery } from "../api";
import { useCanSell } from "../use-profile";
import { canChoosePolicy } from "./status";

export const OLD_TEXT_NOTE =
  "Travelers don't see this text any more. The policy counts for every new booking.";

/** The policy of a tour, and what the provider wrote before there were policies. */
export function TourCancellation({ tour }: { tour: OwnTour }) {
  const { cancellation_terms: terms, cancellation_policy: old } = tour;
  const canChoose = useCanSell() && canChoosePolicy(tour);
  if (!terms) return null;
  return (
    <Section title="Cancellation">
      {canChoose ? <PolicyChoice tour={tour} terms={terms} /> : <CancellationTerms terms={terms} />}
      {old ? (
        <>
          <p className="mt-4 text-sm text-muted-foreground">{OLD_TEXT_NOTE}</p>
          <Quote title="Your old cancellation text">{old}</Quote>
        </>
      ) : null}
    </Section>
  );
}

/** Saved on its own, apart from the details that our team has to approve. */
function PolicyChoice({ tour, terms }: { tour: OwnTour; terms: Terms }) {
  const queryClient = useQueryClient();
  const { data: policies = [], error, isFetching, refetch } = useQuery(policiesQuery);
  const [picked, setPicked] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const chosen = policies.find(({ id }) => id === picked && id !== terms.policy_id);
  // A policy that isn't offered any more stays with the tours that have it.
  const offered = policies.some(({ id }) => id === terms.policy_id);

  const save = async (policyId: string) => {
    setBusy(true);
    setProblem(null);
    try {
      keepTour(queryClient, await choosePolicy(tour.id, policyId));
      setSaved(true);
      setPicked(null);
    } catch (error) {
      setProblem(errorMessage(error));
      if (error instanceof ApiError && [403, 404, 409].includes(error.status))
        void queryClient.invalidateQueries({ queryKey: ["provider"] });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid gap-4">
      <FormField
        label="Cancellation policy"
        hint="For new bookings. Bookings you already have keep the policy they were made with."
        className="sm:max-w-80"
      >
        <Select
          value={chosen?.id ?? terms.policy_id ?? ""}
          disabled={busy}
          onChange={(event) => {
            setPicked(event.target.value);
            setSaved(false);
            setProblem(null);
          }}
        >
          {offered ? null : <option value={terms.policy_id ?? ""}>{terms.name}</option>}
          {policies.map(({ id, name }) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </Select>
      </FormField>
      {error && !policies.length ? (
        <Alert tone="danger">
          <p>The other policies didn't load.</p>
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="mt-2"
            loading={isFetching}
            onClick={() => void refetch()}
          >
            Try again
          </Button>
        </Alert>
      ) : null}
      <CancellationTerms
        terms={
          chosen
            ? {
                policy_id: chosen.id,
                name: chosen.name,
                description: chosen.description,
                rules: chosen.rules,
              }
            : terms
        }
      />
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="button"
          loading={busy}
          disabled={!chosen}
          onClick={() => chosen && void save(chosen.id)}
        >
          Use this policy
        </Button>
        <p role="status" className="min-w-0 flex-1 text-sm font-medium">
          {chosen
            ? `Not saved yet. The tour still has "${terms.name}".`
            : saved
              ? `New bookings get "${terms.name}" from now on.`
              : null}
        </p>
      </div>
    </div>
  );
}
