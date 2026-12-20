import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError } from "@/test/handlers";
import { asProvider, makeOwnDate, makeOwnTour, TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Tour = ReturnType<typeof makeOwnTour>;
type OwnDate = ReturnType<typeof makeOwnDate>;
const PATH = `/provider/tours/${TOUR_ID}/dates`;

function serveDates(dates: OwnDate[], tour: Partial<Tour> = {}) {
  const state = { dates };
  server.use(
    ...asProvider().handlers,
    http.get(`${API}/provider/tours/${TOUR_ID}`, () =>
      HttpResponse.json(makeOwnTour({ status: "published", ...tour })),
    ),
    http.get(`${API}/provider/tours/${TOUR_ID}/dates`, () => HttpResponse.json(state.dates)),
  );
  return state;
}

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
    const day = await screen.findByLabelText("Date");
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
    await user.click(screen.getByRole("button", { name: /^Change start time on/ }));
    const dialog = await screen.findByRole("dialog");
    const time = within(dialog).getByLabelText("Start time");
    await user.clear(time);
    await user.type(time, "10:00");
    await user.click(within(dialog).getByRole("button", { name: "Save start time" }));
    await waitFor(() => expect(sent).toEqual([{ start_time: "10:00" }]));
    expect(await screen.findByText(/Dec 20, 2099, 10:00 AM/)).toBeInTheDocument();
  });

  it("offers no new start time once travelers have booked", async () => {
    serveDates([makeOwnDate()]);
    renderApp(PATH);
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
    await user.click(await screen.findByRole("button", { name: /^Close/ }));
    expect(await screen.findByText("Closed")).toBeInTheDocument();
    const again = screen.getByRole("button", { name: /^Open .* again$/ });
    expect(again).toHaveFocus();
    await user.click(again);
    await waitFor(() => expect(screen.queryByText("Closed")).not.toBeInTheDocument());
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
    expect(screen.getAllByRole("button", { name: /^Change places/ })).toHaveLength(1);
  });

  it("can't change the dates of a hidden tour", async () => {
    serveDates([makeOwnDate()], { status: "hidden" });
    renderApp(PATH);
    expect(await screen.findByText(/can't be changed any more/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add date" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Close/ })).not.toBeInTheDocument();
  });
});
