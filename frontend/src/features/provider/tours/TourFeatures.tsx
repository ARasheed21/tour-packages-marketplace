import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useId, useState } from "react";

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
import { type Answer, answersOf, type FeatureChoices } from "./use-feature-choices";

const ANSWERS: readonly [Answer, string][] = [
  [true, "Yes"],
  [false, "No"],
  [null, "Not answered"],
];

/** What the tour offers. Saved on its own, also while the tour is live. */
export function TourFeatures({ tour, choices }: { tour: OwnTour; choices: FeatureChoices }) {
  const canAnswer = useCanSell() && takesLiveChanges(tour);
  if (!canAnswer)
    return (
      <FeatureAnswers tour={tour}>
        {choices.unsaved ? <NotSaved choices={choices} /> : null}
      </FeatureAnswers>
    );
  return (
    <Section title="Features">
      <AnswerForm tour={tour} choices={choices} />
    </Section>
  );
}

/** The answers without a form, for our team and for a tour that can't be changed now. */
export function FeatureAnswers({
  tour,
  children,
}: {
  tour: Pick<OwnTour, "features">;
  children?: ReactNode;
}) {
  const { data: list } = useQuery(tourFeaturesQuery);
  const answers = answersOf(tour);
  const named = (answer: boolean) =>
    Object.entries(answers)
      .filter(([, given]) => given === answer)
      .map(([key]) => featureName(list, key))
      .join(", ");
  return (
    <Section title="Features">
      {children}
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

/** The tour got locked, here or elsewhere, before the answers were saved. */
function NotSaved({ choices }: { choices: FeatureChoices }) {
  const { data: list } = useQuery(tourFeaturesQuery);
  return (
    <Alert tone="danger" className="mb-5">
      <p className="font-semibold">These answers are not saved</p>
      <p>This tour can't be changed now. You can choose them again when it can.</p>
      <ul className="mt-2 list-inside list-disc">
        {Object.entries(choices.changes).map(([key, answer]) => (
          <li key={key}>
            {featureName(list, key)}: {ANSWERS.find(([value]) => value === answer)?.[1]}
          </li>
        ))}
      </ul>
      <div className="mt-2">
        <Button type="button" size="sm" variant="outline" onClick={() => choices.forget()}>
          Discard these answers
        </Button>
      </div>
    </Alert>
  );
}

function AnswerForm({ tour, choices }: { tour: OwnTour; choices: FeatureChoices }) {
  const queryClient = useQueryClient();
  const { data: list, error, isFetching, refetch } = useQuery(tourFeaturesQuery);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  const { unsaved } = choices;

  /** The API refused a key: a feature was taken out of the list while this page was open. */
  const loadListAgain = async () => {
    const { data: now, isSuccess } = await refetch();
    if (isSuccess) choices.forget(now);
  };

  const save = async () => {
    setBusy(true);
    setProblem(null);
    try {
      keepTour(queryClient, await setFeatures(tour.id, choices.changes));
      choices.forget();
      setSaved(true);
    } catch (error) {
      const listChanged = error instanceof ApiError && error.status === 422;
      if (listChanged) await loadListAgain();
      setProblem(
        listChanged
          ? "The list of features has changed. Check your answers and save again."
          : errorMessage(error),
      );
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
                  answer={choices.answer(key)}
                  onChange={(answer) => {
                    choices.choose(key, answer);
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
      className="flex flex-wrap items-center justify-between gap-x-6 py-1"
    >
      <span id={id} className="min-w-48 flex-1 text-sm font-medium">
        {label}
      </span>
      <div className="flex gap-x-5">
        {ANSWERS.map(([value, name]) => (
          <label
            key={name}
            className="flex min-h-11 cursor-pointer items-center gap-2 text-sm has-disabled:cursor-not-allowed"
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
