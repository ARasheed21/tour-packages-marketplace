import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError } from "@/test/handlers";
import {
  asProvider,
  makeOwnDate,
  makeOwnTour,
  makeSuggestion,
  makeSuggestions,
  TOUR_ID,
} from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type OwnDate = ReturnType<typeof makeOwnDate>;
type Answer = ReturnType<typeof makeSuggestions>;
const PATH = `/provider/tours/${TOUR_ID}/dates`;
const LOWER = /may cancel and book again at the lower price/;

/** The API with one date. What it answers can be changed while the test runs. */
function serve(answer: Answer, date: Partial<OwnDate> = {}, tour = {}) {
  const state = {
    answer,
    date: makeOwnDate(date),
    asked: 0,
    refuse: false,
    used: [] as string[],
    dismissed: [] as unknown[],
    lowest: [] as unknown[],
  };
  const suggested = "/provider/price-suggestions/:id";
  server.use(
    ...asProvider().handlers,
    http.get(`${API}/provider/tours/${TOUR_ID}`, () =>
      HttpResponse.json(makeOwnTour({ status: "published", ...tour })),
    ),
    http.get(`${API}/provider/tours/${TOUR_ID}/dates`, () => HttpResponse.json([state.date])),
    http.post(`${API}/provider/tours/${TOUR_ID}/price-suggestions`, () => {
      state.asked += 1;
      return HttpResponse.json(state.answer);
    }),
    http.post(`${API}${suggested}/use`, ({ params }) => {
      state.used.push(String(params.id));
      if (state.refuse) return apiError(409, "SUGGESTION_OUTDATED");
      const price = state.answer.items[0]?.suggestion?.suggested_price ?? null;
      state.date = makeOwnDate({ ...date, price_per_person: price, effective_price: price });
      state.answer = makeSuggestions(null);
      return HttpResponse.json(state.date);
    }),
    http.post(`${API}${suggested}/dismiss`, async ({ request }) => {
      state.dismissed.push(await request.json());
      if (state.refuse) return apiError(409, "SUGGESTION_OUTDATED");
      state.answer = makeSuggestions(null);
      return new HttpResponse(null, { status: 204 });
    }),
    http.patch(`${API}/provider/tour-dates/date-1`, () => HttpResponse.json(state.date)),
    http.put(`${API}/provider/tours/${TOUR_ID}/lowest-price`, async ({ request }) => {
      const body = (await request.json()) as { lowest_price: string | null };
      state.lowest.push(body);
      state.answer = { ...state.answer, lowest_price: body.lowest_price };
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return state;
}

const priced = (text: string) => (_: string, element: Element | null) =>
  element?.tagName === "P" && element.textContent === text;

describe("Price suggestions", () => {
  it("shows the price, the reasons and the evidence, and uses it at once", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    expect(await screen.findByText("Suggested price: $75")).toBeInTheDocument();
    expect(screen.getByText("Good evidence")).not.toBeVisible();
    await user.click(screen.getByRole("button", { name: /^Why \$75 on/ }));
    expect(screen.getByText("Good evidence")).toBeVisible();
    expect(screen.getByText("15 of 20 places are sold with 21 days left.")).toBeInTheDocument();
    expect(screen.getByText("Similar tours cost about $90.")).toBeInTheDocument();
    expect(screen.getByText(/You decide\.$/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Use \$75 on .*Dec 20, 2099/ }));
    const done = await screen.findByText("The price is now $75.");
    expect(done.closest("[tabindex]")).toHaveFocus();
    expect(screen.getByText(priced("$75 per person"))).toBeInTheDocument();
    expect(await screen.findByText(/No price suggestion\. Nothing to change/)).toBeInTheDocument();
    expect(screen.queryByText("Suggested price: $75")).not.toBeInTheDocument();
    expect(state.used).toEqual(["s1"]);
  });

  it("asks first when a lower price meets travelers who have places", async () => {
    const cut = makeSuggestion({ suggested_price: "60.00", evidence: "limited" });
    const state = serve(makeSuggestions(cut));
    const { user } = renderApp(PATH);
    expect(await screen.findByText("Limited evidence")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Use \$60/ }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(LOWER)).toBeInTheDocument();
    expect(state.used).toEqual([]);
    await user.click(dialog.getByRole("button", { name: "Use $60" }));
    expect(await screen.findByText("The price is now $60.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(state.used).toEqual(["s1"]);
  });

  it("lowers the price of an empty date without a question", async () => {
    serve(makeSuggestions(makeSuggestion({ suggested_price: "60.00" })), { reserved_capacity: 0 });
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: /^Use \$60/ }));
    expect(await screen.findByText("The price is now $60.")).toBeInTheDocument();
  });

  it("says that a suggestion is out of date, and shows the new one", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    const button = await screen.findByRole("button", { name: /^Use \$75/ });
    state.refuse = true;
    state.answer = makeSuggestions(makeSuggestion({ id: "s2", suggested_price: "70.00" }));
    await user.click(button);
    expect(await screen.findByRole("alert")).toHaveTextContent("This suggestion is out of date.");
    expect(await screen.findByText("Suggested price: $70")).toBeInTheDocument();
    state.refuse = false;
    await user.click(screen.getByRole("button", { name: /^Use \$70/ }));
    expect(await screen.findByText("The price is now $70.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(state.used).toEqual(["s1", "s2"]);
  });

  it.each([
    ["the lower price", /^Use \$60/, "Use $60"],
    ["dismissing", /^Dismiss the suggestion for/, "Dismiss"],
  ])("explains a refusal in the window for %s, when none is left", async (_, open, confirm) => {
    const state = serve(makeSuggestions(makeSuggestion({ suggested_price: "60.00" })));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: /^Why/ }));
    await user.click(screen.getByRole("button", { name: open }));
    const dialog = within(await screen.findByRole("dialog"));
    state.refuse = true;
    state.answer = makeSuggestions(null);
    await user.click(dialog.getByRole("button", { name: confirm }));
    // The page behind the window has the new answer, and the window still says why.
    const none = await screen.findByText(/^No price suggestion\./);
    expect(dialog.getByText(/This suggestion is out of date/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(none.closest("[tabindex]")).toHaveFocus());
    expect(screen.queryByRole("button", { name: open })).not.toBeInTheDocument();
  });

  it("keeps the keyboard's place when a refused suggestion goes away", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    const button = await screen.findByRole("button", { name: /^Use \$75/ });
    state.refuse = true;
    state.answer = makeSuggestions(null);
    await user.click(button);
    const none = await screen.findByText(/^No price suggestion\./);
    expect(screen.getByRole("alert")).toHaveTextContent("This suggestion is out of date.");
    expect(none.closest("[tabindex]")).toHaveFocus();
  });

  it("stops saying what the price is once it is another one", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: /^Use \$75/ }));
    expect(await screen.findByText("The price is now $75.")).toBeInTheDocument();
    state.date = { ...state.date, price_per_person: "99.00", effective_price: "99.00" };
    await user.click(screen.getByRole("button", { name: /^Change \w{3}, / }));
    await user.click(screen.getByRole("button", { name: /^Change price of/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText(/^Price per person/));
    await user.type(dialog.getByLabelText(/^Price per person/), "99");
    await user.click(dialog.getByRole("button", { name: "Save price" }));
    expect(await screen.findByText(priced("$99 per person"))).toBeInTheDocument();
    expect(screen.queryByText("The price is now $75.")).not.toBeInTheDocument();
  });

  it("says that only the next 100 dates are covered", async () => {
    const dates = Array.from({ length: 101 }, (_, i) => makeOwnDate({ id: `date-${i}` }));
    const items = dates.slice(0, 100).map(({ id }) => ({
      tour_date_id: id,
      suggestion: null,
      none: { reason: "no_rule", message: "Nothing to change now." },
    }));
    serve(makeSuggestions(null, { items }));
    server.use(http.get(`${API}/provider/tours/${TOUR_ID}/dates`, () => HttpResponse.json(dates)));
    renderApp(PATH);
    expect(await screen.findByText(/They cover the next 100 dates\./)).toBeInTheDocument();
  });

  it("dismisses one, with a reason or without", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    const open = async () => {
      await user.click(await screen.findByRole("button", { name: /^Why \$/ }));
      await user.click(screen.getByRole("button", { name: /^Dismiss the suggestion for/ }));
      return within(await screen.findByRole("dialog"));
    };
    let dialog = await open();
    await user.click(dialog.getByRole("button", { name: "Dismiss" }));
    expect(await screen.findByText(/^No price suggestion\./)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());

    // It comes back later, for example the next day.
    state.answer = makeSuggestions(makeSuggestion({ id: "s2" }));
    await user.click(screen.getByRole("button", { name: "Set lowest price" }));
    dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Save lowest price" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    dialog = await open();
    await user.selectOptions(dialog.getByLabelText(/^Why\?/), "The price is too high");
    await user.click(dialog.getByRole("button", { name: "Dismiss" }));
    await waitFor(() =>
      expect(state.dismissed).toEqual([{ reason: null }, { reason: "too_high" }]),
    );
  });

  it("sets and removes the lowest price", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Set lowest price" }));
    let dialog = within(await screen.findByRole("dialog"));
    await user.type(dialog.getByLabelText(/^Lowest price per person/), "0");
    await user.click(dialog.getByRole("button", { name: "Save lowest price" }));
    expect(await dialog.findByText(/Enter a price above 0/)).toBeInTheDocument();
    await user.clear(dialog.getByLabelText(/^Lowest price per person/));
    await user.type(dialog.getByLabelText(/^Lowest price per person/), "55.50");
    await user.click(dialog.getByRole("button", { name: "Save lowest price" }));
    expect(await screen.findByText("They never go below $55.50.")).toBeInTheDocument();

    await user.click(await screen.findByRole("button", { name: "Change lowest price" }));
    dialog = within(await screen.findByRole("dialog"));
    await user.clear(dialog.getByLabelText(/^Lowest price per person/));
    await user.click(dialog.getByRole("button", { name: "Save lowest price" }));
    expect(await screen.findByText(/You have set no lowest price/)).toBeInTheDocument();
    expect(state.lowest).toEqual([{ lowest_price: "55.50" }, { lowest_price: null }]);
  });

  it("keeps the dates when the suggestions fail, and can try again", async () => {
    const state = serve(makeSuggestions(makeSuggestion()));
    server.use(
      http.post(
        `${API}/provider/tours/${TOUR_ID}/price-suggestions`,
        () => apiError(500, "INTERNAL_ERROR"),
        { once: true },
      ),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText(/The price suggestions didn't load/)).toBeInTheDocument();
    expect(screen.getByText("3 of 12 places taken", { exact: false })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Suggested price: $75")).toBeInTheDocument();
    expect(state.asked).toBe(1);
  });

  it("hides a suggestion that was made for another price", async () => {
    const state = serve(makeSuggestions(makeSuggestion({ current_price: "64.00" })));
    renderApp(PATH);
    await waitFor(() => expect(state.asked).toBe(1));
    expect(await screen.findByText(/You decide\.$/)).toBeInTheDocument();
    expect(screen.queryByText(/^Suggested price/)).not.toBeInTheDocument();
  });

  it("shows nothing when our team has switched them off", async () => {
    const state = serve(makeSuggestions(null, { enabled: false, items: [] }));
    renderApp(PATH);
    await waitFor(() => expect(state.asked).toBe(1));
    expect(await screen.findByRole("button", { name: /^Change \w{3}, / })).toBeInTheDocument();
    expect(screen.queryByText(/suggestion/i)).not.toBeInTheDocument();
  });

  it("doesn't ask while the tour is offline", async () => {
    const state = serve(makeSuggestions(makeSuggestion()), {}, { status: "unpublished" });
    renderApp(PATH);
    expect(await screen.findByRole("button", { name: /^Change \w{3}, / })).toBeInTheDocument();
    expect(state.asked).toBe(0);
  });
});
