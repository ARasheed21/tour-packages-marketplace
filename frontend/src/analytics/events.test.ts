import catalog from "../../../docs/analytics/catalog.json";

import type { PageName, RefusalReason, WebEvent } from "./events";

type Named<N extends WebEvent["name"]> = Extract<WebEvent, { name: N }>;
type PropsOf<N extends WebEvent["name"]> = Named<N> extends { props: infer P } ? P : object;

/**
 * The names of events.ts for the test to read. TypeScript refuses this when one is missing or too
 * many, so the test below compares the types themselves with what the API takes.
 */
const EVENTS: {
  [N in WebEvent["name"]]: {
    subject: Named<N> extends { subjectId: string } ? true : false;
    props: { [P in keyof Required<PropsOf<N>>]: true };
  };
} = {
  page_opened: { subject: false, props: { page: true } },
  tours_searched: {
    subject: false,
    props: {
      destination: true,
      category: true,
      sort: true,
      has_words: true,
      by_sentence: true,
      min_price: true,
      max_price: true,
      results: true,
    },
  },
  tour_viewed: { subject: true, props: { price: true } },
  sign_in_asked: { subject: true, props: {} },
  booking_form_opened: { subject: true, props: { price: true } },
  quote_seen: { subject: true, props: { item_id: true, group: true, price: true } },
  booking_sent: { subject: true, props: { item_id: true, group: true, price: true } },
  booking_refused: { subject: true, props: { item_id: true, group: true, reason: true } },
};

const PAGES: Record<PageName, true> = {
  home: true,
  tours: true,
  tour: true,
  book: true,
  login: true,
  register: true,
  forgot_password: true,
  reset_password: true,
  account: true,
  bookings: true,
  notifications: true,
  privacy: true,
  other: true,
};
const REASONS: Record<RefusalReason, true> = {
  sold_out: true,
  group_too_large: true,
  date_closed: true,
  too_many_requests: true,
  other: true,
};

describe("the website's events", () => {
  it("are the ones the API takes, with the same properties", () => {
    const taken = Object.entries(catalog.events)
      .filter(([, { source }]) => source === "web")
      .map(([name, { subject, props }]) => ({
        name,
        subject,
        props: Object.keys("properties" in props ? props.properties : {}).sort(),
      }));
    const ours = Object.entries(EVENTS).map(([name, { subject, props }]) => ({
      name,
      subject,
      props: Object.keys(props).sort(),
    }));
    const byName = (a: { name: string }, b: { name: string }) => a.name.localeCompare(b.name);
    expect(ours.sort(byName)).toEqual(taken.sort(byName));
  });

  it("have the same choices", () => {
    const { page_opened, booking_refused, tours_searched } = catalog.events;
    expect(Object.keys(PAGES).sort()).toEqual(page_opened.props.properties.page.enum.sort());
    expect(Object.keys(REASONS).sort()).toEqual(
      booking_refused.props.properties.reason.enum.sort(),
    );
    expect(tours_searched.props.properties.results.enum).toEqual(["0", "1-5", "6+"]);
  });
});
