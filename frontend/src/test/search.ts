import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";

import { API } from "./handlers";
import { makeCard } from "./tours";

type Schemas = components["schemas"];
export type Answer = Schemas["TourSearchAnswer"];

export function makeFound(
  overrides: Partial<Schemas["FoundTourOut"]> = {},
): Schemas["FoundTourOut"] {
  return { ...makeCard(), not_confirmed: [], ...overrides };
}

const NOTHING_UNDERSTOOD: Schemas["UnderstoodOut"] = {
  destination: null,
  category: null,
  min_price: null,
  max_price: null,
  min_duration: null,
  max_duration: null,
  group_size: null,
  min_rating: null,
  month: null,
  features: [],
  words: "",
  ignored: [],
};

export function makeAnswer(
  understood: Partial<Schemas["UnderstoodOut"]> = {},
  rest: Partial<Omit<Answer, "understood">> = {},
): Answer {
  return {
    items: [makeFound()],
    understood: { ...NOTHING_UNDERSTOOD, ...understood },
    mode: "full",
    closest_only: false,
    ...rest,
  };
}

/**
 * Answers sentences as given. What was understood and changed, it answers as the API does: with the
 * filters that were sent. Remembers the queries.
 */
export function serveSearch(answers: Record<string, Answer | (() => Promise<Answer>)> = {}) {
  const asked: string[] = [];
  const handler = http.get(`${API}/search/tours`, async ({ request }) => {
    const query = new URL(request.url).searchParams;
    asked.push(query.toString());
    const answer = answers[query.get("q") ?? ""];
    if (answer) return HttpResponse.json(typeof answer === "function" ? await answer() : answer);
    const sent = Object.fromEntries([...query].filter(([name]) => name !== "features"));
    const { q, words = "", ...filters } = sent;
    return HttpResponse.json(
      makeAnswer({
        ...filters,
        words: q ?? words,
        features: query.getAll("features"),
      }),
    );
  });
  return { asked, handler };
}
