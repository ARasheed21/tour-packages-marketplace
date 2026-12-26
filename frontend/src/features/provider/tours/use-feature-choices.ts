import { useState } from "react";

import type { OwnTour } from "../api";

/** Null: not answered, which is something else than a "no". */
export type Answer = boolean | null;

/** For the moment of a release when the website is newer than the API, which has no answers yet. */
export const answersOf = (tour: Partial<Pick<OwnTour, "features">>) => tour.features ?? {};

export type FeatureChoices = ReturnType<typeof useFeatureChoices>;

/**
 * What was chosen about a tour's features and isn't saved. It lives above the page's layouts, so
 * that it stays when the tour goes offline or gets locked and another layout shows it.
 */
export function useFeatureChoices(tour: OwnTour) {
  const [chosen, setChosen] = useState<Record<string, Answer>>({});
  const saved = answersOf(tour);
  const changes = Object.fromEntries(
    Object.entries(chosen).filter(([key, answer]) => answer !== (saved[key] ?? null)),
  );
  return {
    /** Only what differs from the saved answers, so that saving can't undo another tab's. */
    changes,
    unsaved: Object.keys(changes).length > 0,
    answer: (key: string): Answer => (key in changes ? chosen[key] : saved[key]) ?? null,
    /** Going back to the saved answer is no choice, whatever another tab saves later. */
    choose: (key: string, answer: Answer) =>
      setChosen((before) => {
        const others = Object.entries(before).filter(([other]) => other !== key);
        const chosenNow = answer === (saved[key] ?? null) ? [] : [[key, answer] as const];
        return Object.fromEntries([...others, ...chosenNow]);
      }),
    /** Forgets the choices, or only those about features that aren't in the list. */
    forget: (list?: readonly { key: string }[]) =>
      setChosen((before) =>
        Object.fromEntries(
          Object.entries(before).filter(([key]) => list?.some((known) => known.key === key)),
        ),
      ),
  };
}
