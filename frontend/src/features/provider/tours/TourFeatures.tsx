import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useState } from "react";

import { ApiError, errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Section } from "@/components/ui/section";
import { LoadError, Skeleton } from "@/components/ui/states";
import { Details } from "@/features/bookings/components/Details";
import { tourFeaturesQuery } from "@/features/tours/api";
import { featureGroups, featureName } from "@/features/tours/features";

import { keepTour, type OwnTour, setFeatures } from "../api";
import { useCanSell } from "../use-profile";
import { takesLiveChanges } from "./status";

/** Null: not answered, which is something else than a "no". */
type Answer = boolean | null;
const ANSWERS: readonly [Answer, string][] = [
  [true, "Yes"],
  [false, "No"],
  [null, "Not answered"],
];

/** For the moment of a release when the website is newer than the API, which has no answers yet. */
const answersOf = (tour: Partial<Pick<OwnTour, "features">>) => tour.features ?? {};

/** What the tour offers. Saved on its own, also while the tour is live. */
export function TourFeatures({
  tour,
  onUnsaved,
}: {
  tour: OwnTour;
  /** Told whether something is chosen that isn't saved. */
  onUnsaved: (unsaved: boolean) => void;
}) {
  const canAnswer = useCanSell() && takesLiveChanges(tour);
  if (!canAnswer) return <FeatureAnswers tour={tour} />;
  return (
    <Section title="Features">
      <AnswerForm tour={tour} onUnsaved={onUnsaved} />
    </Section>
  );
}

/** The answers without a form, for our team and for a tour that can't be changed now. */
export function FeatureAnswers({ tour }: { tour: Pick<OwnTour, "features"> }) {
  const { data: list } = useQuery(tourFeaturesQuery);
  const answers = answersOf(tour);
  const named = (answer: boolean) =>
    Object.entries(answers)
      .filter(([, given]) => given === answer)
      .map(([key]) => featureName(list, key))
      .join(", ");
  return (
    <Section title="Features">
      {Object.keys(answers).length ? (
        <Details
          rows={[
            ["Yes", named(true)],
            ["No", named(false)],
          ]}
        />
      ) : (
        <p className="text-sm text-muted-foreground">No feature is answered.</p>
      )}
    </Section>
  );
}

function AnswerForm({ tour, onUnsaved }: { tour: OwnTour; onUnsaved: (unsaved: boolean) => void }) {
  const queryClient = useQueryClient();
  const { data: list, error, isFetching, refetch } = useQuery(tourFeaturesQuery);
  // Only what was chosen here, so that an answer saved in another tab stays.
  const [chosen, setChosen] = useState<Record<string, Answer>>({});
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const current = answersOf(tour);
  const savedAnswer = (key: string): Answer => current[key] ?? null;
  const unsaved = Object.entries(chosen).some(([key, answer]) => answer !== savedAnswer(key));
  useEffect(() => {
    onUnsaved(unsaved);
    return () => onUnsaved(false);
  }, [unsaved, onUnsaved]);

  const save = async () => {
    // Also those that the list here doesn't have (yet): the API replaces all answers.
    const answers: Record<string, boolean> = {};
    for (const [key, answer] of Object.entries({ ...current, ...chosen }))
      if (answer !== null) answers[key] = answer;
    setBusy(true);
    setProblem(null);
    try {
      keepTour(queryClient, await setFeatures(tour.id, answers));
      setChosen({});
      setSaved(true);
    } catch (error) {
      setProblem(errorMessage(error));
      if (error instanceof ApiError && [403, 404, 409].includes(error.status))
        void queryClient.invalidateQueries({ queryKey: ["provider"] });
    } finally {
      setBusy(false);
    }
  };

  if (!list)
    return error ? (
      <LoadError
        title="The list of features didn't load"
        error={error}
        retrying={isFetching}
        onRetry={() => void refetch()}
      />
    ) : (
      <Skeleton className="h-80" />
    );
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        void save();
      }}
    >
      <p className="max-w-prose text-sm text-muted-foreground">
        Travelers can filter by these. Leave out what you are not sure about.
      </p>
      <div className="mt-5 grid gap-6">
        {featureGroups(list).map(({ title, features }) => (
          <fieldset key={title} disabled={busy} className="min-w-0">
            <legend className="mb-1 font-semibold">{title}</legend>
            <div className="divide-y divide-border">
              {features.map(({ key, label }) => (
                <FeatureChoice
                  key={key}
                  label={label}
                  answer={key in chosen ? (chosen[key] ?? null) : savedAnswer(key)}
                  onChange={(answer) => {
                    setChosen((before) => ({ ...before, [key]: answer }));
                    setSaved(false);
                    setProblem(null);
                  }}
                />
              ))}
            </div>
          </fieldset>
        ))}
      </div>
      {problem ? (
        <Alert tone="danger" className="mt-4">
          {problem}
        </Alert>
      ) : null}
      <div className="mt-5 flex flex-wrap items-center gap-3">
        <Button type="submit" loading={busy} disabled={!unsaved}>
          Save features
        </Button>
        <p role="status" className="min-w-0 flex-1 text-sm font-medium">
          {unsaved ? "Not saved yet." : saved ? "Your answers are saved." : null}
        </p>
      </div>
    </form>
  );
}

function FeatureChoice({
  label,
  answer,
  onChange,
}: {
  label: string;
  answer: Answer;
  onChange: (answer: Answer) => void;
}) {
  const id = useId();
  return (
    <div
      role="radiogroup"
      aria-labelledby={id}
      className="flex flex-wrap items-center justify-between gap-x-6 py-1.5"
    >
      <span id={id} className="min-w-48 flex-1 text-sm font-medium">
        {label}
      </span>
      <div className="flex gap-x-5">
        {ANSWERS.map(([value, name]) => (
          <label
            key={name}
            className="flex min-h-10 cursor-pointer items-center gap-2 text-sm has-disabled:cursor-not-allowed"
          >
            <input
              type="radio"
              name={id}
              checked={answer === value}
              onChange={() => onChange(value)}
              className="size-4.5 shrink-0 cursor-[inherit] accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            />
            {name}
          </label>
        ))}
      </div>
    </div>
  );
}
