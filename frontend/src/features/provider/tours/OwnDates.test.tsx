import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError } from "@/test/handlers";
import { asProvider, makeOwnDate, makeOwnTour, noSuggestions, TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Tour = ReturnType<typeof makeOwnTour>;
type OwnDate = ReturnType<typeof makeOwnDate>;
const PATH = `/provider/tours/${TOUR_ID}/dates`;

function serveDates(dates: OwnDate[], tour: Partial<Tour> = {}) {
  const state = { dates };
  server.use(
    ...asProvider().handlers,
    noSuggestions,
    http.get(`${API}/provider/tours/${TOUR_ID}`, () =>
      HttpResponse.json(makeOwnTour({ status: "published", ...tour })),
    ),
    http.get(`${API}/provider/tours/${TOUR_ID}/dates`, () => HttpResponse.json(state.dates)),
  );
  return state;
}

type User = ReturnType<typeof renderApp>["user"];

/** Shows what can be changed about the first date. */
async function openChanges(user: User) {
  const [button] = await screen.findAllByRole("button", { name: /^Change \w{3}, / });
  if (!button) throw new Error("no date");
  await user.click(button);
}

/** The price of a date is one sentence, with the number in bold. */
const priced = (text: string) =>
  screen.findByText((_, element) => element?.tagName === "P" && element.textContent === text);

describe("Tour dates", () => {
  it("adds a date and gets ready for the next free day", async () => {
    const state = serveDates([makeOwnDate({ id: "x", date: "2099-12-22" })]);
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/provider/tours/${TOUR_ID}/dates`, async ({ request }) => {
        const body = (await request.json()) as { date: string; capacity: number };
        sent.push(body);
        const added = makeOwnDate({ id: "new", reserved_capacity: 0, ...body });
        state.dates = [added, ...state.dates];
        return HttpResponse.json(added, { status: 201 });
      }),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText("3 of 12 places taken", { exact: false })).toBeInTheDocument();
    expect(screen.queryByLabelText("Date")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add a date" }));
    const day = screen.getByLabelText("Date");
    expect(day).toHaveFocus();
    // The largest group is a good first guess for the places.
    expect(screen.getByLabelText("Places")).toHaveValue("12");
    expect(screen.getByLabelText("Start time")).toHaveValue("09:00");
    await user.click(screen.getByRole("button", { name: "Add date" }));
    expect(await screen.findByText("Choose a date.")).toBeInTheDocument();
    await user.type(day, "2020-01-01");
    expect(await screen.findByText("Choose today or a later day.")).toBeInTheDocument();
    await user.clear(day);
    await user.type(day, "2099-12-22");
    expect(await screen.findByText("This tour already has this date.")).toBeInTheDocument();
    await user.clear(day);
    await user.type(day, "2099-12-21");
    await user.click(screen.getByRole("button", { name: "Add date" }));

    expect(await screen.findByText(/is added\./)).toBeInTheDocument();
    expect(sent).toEqual([{ date: "2099-12-21", start_time: "09:00", capacity: 12 }]);
    expect(day).toHaveValue("2099-12-23");
    expect(screen.getByText("0 of 12 places taken")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Close form" }));
    expect(screen.queryByLabelText("Date")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a date" })).toHaveFocus();
  });

  it("keeps the form open after the first date, and says that it is added", async () => {
    const state = serveDates([]);
    server.use(
      http.post(`${API}/provider/tours/${TOUR_ID}/dates`, async ({ request }) => {
        const added = makeOwnDate({ id: "new", ...((await request.json()) as Partial<OwnDate>) });
        state.dates = [added];
        return HttpResponse.json(added, { status: 201 });
      }),
    );
    const { user } = renderApp(PATH);
    const day = await screen.findByLabelText("Date");
    expect(screen.queryByRole("button", { name: "Close form" })).not.toBeInTheDocument();
    await user.type(day, "2099-12-21");
    await user.click(screen.getByRole("button", { name: "Add date" }));
    expect(await screen.findByText(/is added\./)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Close form" })).toBeInTheDocument();
    expect(day).toHaveValue("2099-12-22");
  });

  it("asks for the tour's time zone before the first date", async () => {
    serveDates([], { time_zone: null });
    renderApp(PATH);
    expect(await screen.findByRole("link", { name: "Choose a time zone" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add date" })).not.toBeInTheDocument();
  });

  it("moves the start of a date nobody booked, on the tour's clock", async () => {
    const state = serveDates([makeOwnDate({ reserved_capacity: 0 })]);
    const sent: unknown[] = [];
    server.use(
      http.patch(`${API}/provider/tour-dates/date-1`, async ({ request }) => {
        const body = (await request.json()) as { start_time: string };
        sent.push(body);
        const moved = makeOwnDate({
          reserved_capacity: 0,
          start_time: body.start_time,
          starts_at: "2099-12-20T08:00:00Z",
        });
        state.dates = [moved];
        return HttpResponse.json(moved);
      }),
    );
    const { user } = renderApp(PATH);
    expect(
      await screen.findByText("Start times are Cairo time, where the tour happens."),
    ).toBeInTheDocument();
    await openChanges(user);
    await user.click(screen.getByRole("button", { name: /^Change start time on/ }));
    const dialog = await screen.findByRole("dialog");
    const time = within(dialog).getByLabelText("Start time");
    await user.clear(time);
    await user.type(time, "10:00");
    await user.click(within(dialog).getByRole("button", { name: "Save start time" }));
    await waitFor(() => expect(sent).toEqual([{ start_time: "10:00" }]));
    expect(
      await screen.findByRole("button", { name: /^Change Sun, Dec 20, 2099, 10:00 AM$/ }),
    ).toBeInTheDocument();
  });

  it("offers no new start time once travelers have booked", async () => {
    serveDates([makeOwnDate()]);
    const { user } = renderApp(PATH);
    await openChanges(user);
    await screen.findByRole("button", { name: /^Change places on/ });
    expect(screen.queryByRole("button", { name: /^Change start time on/ })).not.toBeInTheDocument();
  });

  it("doesn't go below the places that are taken", async () => {
    serveDates([makeOwnDate()]);
    let sent: unknown;
    server.use(
      http.patch(`${API}/provider/tour-dates/date-1`, async ({ request }) => {
        sent = await request.json();
        return apiError(409, "CAPACITY_BELOW_RESERVED", { requested: 4, reserved: 5 });
      }),
    );
    const { user } = renderApp(PATH);
    await openChanges(user);
    await user.click(await screen.findByRole("button", { name: /^Change places on/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const places = dialog.getByLabelText("Places");
    await user.clear(places);
    await user.type(places, "2");
    await user.click(dialog.getByRole("button", { name: "Save places" }));
    expect(await dialog.findByText("3 places are already taken.")).toBeInTheDocument();
    expect(sent).toBeUndefined();

    // Somebody booked two more places a moment ago.
    await user.clear(places);
    await user.type(places, "4");
    await user.click(dialog.getByRole("button", { name: "Save places" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("already taken");
    expect(dialog.getByRole("button", { name: "Save places" })).toBeEnabled();
  });

  it("closes a date and opens it again", async () => {
    const state = serveDates([makeOwnDate()]);
    server.use(
      http.patch(`${API}/provider/tour-dates/date-1`, async ({ request }) => {
        const { status } = (await request.json()) as Pick<OwnDate, "status">;
        state.dates = [makeOwnDate({ status })];
        return HttpResponse.json(state.dates[0]);
      }),
    );
    const { user } = renderApp(PATH);
    await openChanges(user);
    await user.click(await screen.findByRole("button", { name: /^Close/ }));
    expect(await screen.findByText("Closed")).toBeInTheDocument();
    const again = screen.getByRole("button", { name: /^Open .* again$/ });
    expect(again).toHaveFocus();
    await user.click(again);
    await waitFor(() => expect(screen.queryByText("Closed")).not.toBeInTheDocument());
  });

  /** Keeps what is sent, and answers as the API does. */
  function answerPrices(state: ReturnType<typeof serveDates>) {
    const sent: unknown[] = [];
    server.use(
      http.patch(`${API}/provider/tour-dates/date-1`, async ({ request }) => {
        const body = (await request.json()) as Pick<OwnDate, "price_per_person">;
        sent.push(body);
        state.dates = state.dates.map((date) => ({ ...date, ...body }));
        return HttpResponse.json(state.dates[0]);
      }),
    );
    return sent;
  }
  const LOWER = /may cancel and book again at the lower price/;

  it("gives a date its own price, and goes back to the tour's", async () => {
    const state = serveDates([makeOwnDate({ reserved_capacity: 0 })]);
    const sent = answerPrices(state);
    const { user } = renderApp(PATH);
    expect(await priced("$65 per person, the tour's price")).toBeInTheDocument();
    await openChanges(user);
    expect(screen.queryByRole("button", { name: /^Use the tour's price/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Change price of/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const price = dialog.getByLabelText("Price per person");
    expect(price).toHaveValue("65.00");
    await user.clear(price);
    await user.click(dialog.getByRole("button", { name: "Save price" }));
    expect(await dialog.findByText(/Enter a price above 0/)).toBeInTheDocument();
    expect(sent).toHaveLength(0);
    // Nobody has a place, so nobody would book again.
    await user.type(price, "50");
    expect(dialog.queryByText(LOWER)).not.toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Save price" }));
    expect(await priced("$50 per person")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Use the tour's price/ }));
    const question = within(await screen.findByRole("dialog"));
    await user.click(question.getByRole("button", { name: "Use $65" }));
    expect(await priced("$65 per person, the tour's price")).toBeInTheDocument();
    expect(sent).toEqual([{ price_per_person: "50" }, { price_per_person: null }]);
  });

  it("warns about a lower price only when travelers have places", async () => {
    serveDates([makeOwnDate({ price_per_person: "80.00", effective_price: "80.00" })]);
    const { user } = renderApp(PATH);
    await openChanges(user);
    await user.click(await screen.findByRole("button", { name: /^Change price of/ }));
    const dialog = within(await screen.findByRole("dialog"));
    const price = dialog.getByLabelText("Price per person");
    expect(dialog.queryByText(LOWER)).not.toBeInTheDocument();
    await user.clear(price);
    expect(dialog.queryByText(LOWER)).not.toBeInTheDocument();
    await user.type(price, "79.99");
    expect(dialog.getByText(LOWER)).toBeInTheDocument();
    await user.clear(price);
    await user.type(price, "80");
    expect(dialog.queryByText(LOWER)).not.toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Not now" }));

    await user.click(await screen.findByRole("button", { name: /^Use the tour's price/ }));
    expect(await screen.findByText(LOWER)).toBeInTheDocument();
  });

  it("adds a date with a price of its own, which the next one starts with", async () => {
    serveDates([]);
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/provider/tours/${TOUR_ID}/dates`, async ({ request }) => {
        const body = (await request.json()) as Partial<OwnDate>;
        sent.push(body);
        return HttpResponse.json(makeOwnDate({ id: "new", ...body }), { status: 201 });
      }),
    );
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Date"), "2099-12-21");
    const price = screen.getByLabelText(/^Price per person/);
    await user.type(price, "0");
    await user.click(screen.getByRole("button", { name: "Add date" }));
    expect(await screen.findByText(/Enter a price above 0/)).toBeInTheDocument();
    await user.clear(price);
    await user.type(price, "90.50");
    await user.click(screen.getByRole("button", { name: "Add date" }));
    expect(await screen.findByText(/is added\./)).toBeInTheDocument();
    expect(sent).toEqual([
      { date: "2099-12-21", start_time: "09:00", capacity: 12, price_per_person: "90.50" },
    ]);
    expect(price).toHaveValue("90.50");
  });

  it("links to the bookings of a date, and folds past dates", async () => {
    serveDates([
      makeOwnDate({ id: "old", date: "2020-01-01", starts_at: "2020-01-01T07:00:00Z" }),
      makeOwnDate(),
    ]);
    renderApp(PATH);
    expect(await screen.findByText("Past dates (1)")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /^Bookings on/, hidden: true })[0]).toHaveAttribute(
      "href",
      `/provider/bookings?tour=${TOUR_ID}&date=2099-12-20`,
    );
    expect(screen.getAllByRole("button", { name: /^Change /, hidden: true })).toHaveLength(
      // The one that opens the row, places and price.
      3,
    );
  });

  it("can't change the dates of a hidden tour", async () => {
    serveDates([makeOwnDate()], { status: "hidden" });
    renderApp(PATH);
    expect(await screen.findByText(/can't be changed any more/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add date" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Close/ })).not.toBeInTheDocument();
  });
});
