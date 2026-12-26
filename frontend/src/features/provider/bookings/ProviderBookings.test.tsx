import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, page } from "@/test/handlers";
import {
  asProvider,
  makeOwnTour,
  makeProviderBooking,
  OWN_BOOKING_ID,
  TOUR_ID,
} from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import { answerBy, canComplete, canMarkNoShow, providerStatusText, utcToday } from "./status";

type Booking = ReturnType<typeof makeProviderBooking>;
const PATH = `/provider/bookings/${OWN_BOOKING_ID}`;
const BOOKING_API = `${API}/provider/bookings/${OWN_BOOKING_ID}`;

function serveBooking(overrides: Partial<Booking> = {}) {
  const state = { booking: makeProviderBooking(overrides) };
  server.use(http.get(BOOKING_API, () => HttpResponse.json(state.booking)));
  return state;
}

describe("What a booking needs", () => {
  it("can be completed once the tour has ended", () => {
    expect(utcToday(new Date("2026-12-19T23:59:00Z"))).toBe("2026-12-19");
    // From 9:00 until midnight in Cairo.
    const trip = {
      status: "accepted",
      starts_at: "2026-12-20T07:00:00Z",
      ends_at: "2026-12-20T22:00:00Z",
      answer_due_at: null,
    } as const;
    expect(canMarkNoShow(trip, new Date("2026-12-20T07:00:00Z"))).toBe(true);
    expect(canComplete(trip, new Date("2026-12-20T21:59:00Z"))).toBe(false);
    expect(providerStatusText(trip, new Date("2026-12-20T21:59:00Z"))).toMatch(/under way/);
    expect(canComplete(trip, new Date("2026-12-20T22:00:00Z"))).toBe(true);
  });

  it("doesn't promise time that is over", () => {
    const trip = {
      status: "pending",
      starts_at: "2026-12-20T07:00:00Z",
      ends_at: "2026-12-20T22:00:00Z",
      answer_due_at: "2026-12-15T10:00:00Z",
    } as const;
    expect(answerBy(trip, new Date("2026-12-15T09:59:00Z"))).toMatch(/^Answer by/);
    expect(answerBy(trip, new Date("2026-12-15T10:00:00Z"))).toBeNull();
    expect(providerStatusText(trip, new Date("2026-12-15T10:00:00Z"))).toContain("is over");
  });
});

describe("Provider bookings", () => {
  beforeEach(() => server.use(...asProvider().handlers));

  it("narrows the list to one tour and date, and back", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/provider/tours/${TOUR_ID}`, () => HttpResponse.json(makeOwnTour())),
      http.get(`${API}/provider/bookings`, ({ request }) => {
        const query = new URL(request.url).searchParams;
        // The menu counts the open requests, 100 at a time.
        if (query.get("limit") !== "100") {
          query.delete("limit");
          asked.push(query.toString());
        }
        return HttpResponse.json(page([makeProviderBooking()]));
      }),
    );
    const { user } = renderApp(`/provider/bookings?tour=${TOUR_ID}&date=2099-12-20`);
    const row = await screen.findByRole("article");
    for (const text of ["Mona Hassan", "2 travelers", "Waiting for your answer", "Answer by"])
      expect(row).toHaveTextContent(text);
    await user.click(screen.getByRole("link", { name: "Accepted" }));
    await user.click(screen.getByRole("link", { name: "Show all tours and dates" }));
    await screen.findByRole("article");
    const narrow = `tour_id=${TOUR_ID}&date_from=2099-12-20&date_to=2099-12-20`;
    expect(asked).toEqual([narrow, `status=accepted&${narrow}`, "status=accepted"]);
  });

  it("accepts a request, and then shows how to reach the traveler", async () => {
    const state = serveBooking({ traveler_note: "We have a stroller." });
    let body: unknown;
    server.use(
      http.post(`${BOOKING_API}/accept`, async ({ request }) => {
        body = await request.json();
        state.booking = {
          ...state.booking,
          status: "accepted",
          answer_due_at: null,
          contact_email: "mona@example.com",
        };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText("We have a stroller.")).toBeInTheDocument();
    expect(screen.queryByText("Contact Mona Hassan")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Accept" }));
    await user.click(await screen.findByRole("button", { name: "Accept request" }));
    expect(await screen.findByRole("link", { name: "mona@example.com" })).toHaveAttribute(
      "href",
      "mailto:mona@example.com",
    );
    expect(body).toEqual({ note: null });
    expect(screen.queryByRole("button", { name: "Decline" })).not.toBeInTheDocument();
  });

  it("offers no late yes", async () => {
    serveBooking({ answer_due_at: "2020-01-01T10:00:00Z" });
    renderApp(PATH);
    expect(await screen.findByText(/The time to answer is over/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Decline" })).toBeInTheDocument();
  });

  it("needs a reason to decline", async () => {
    const state = serveBooking();
    let body: unknown;
    server.use(
      http.post(`${BOOKING_API}/reject`, async ({ request }) => {
        body = await request.json();
        state.booking = { ...state.booking, status: "rejected", provider_note: "Fully booked." };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Decline" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Decline request" }));
    expect(await dialog.findByText("Tell the traveler why.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Reason"), "Fully booked.");
    await user.click(dialog.getByRole("button", { name: "Decline request" }));
    expect(await screen.findByText("Message to the traveler")).toBeInTheDocument();
    expect(body).toEqual({ note: "Fully booked." });
  });

  it("explains in the open window that the traveler cancelled meanwhile", async () => {
    const state = serveBooking();
    server.use(http.post(`${BOOKING_API}/accept`, () => apiError(409, "INVALID_STATE_TRANSITION")));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Accept" }));
    state.booking = { ...state.booking, status: "cancelled", cancellation_reason: "Ill" };
    await user.click(await screen.findByRole("button", { name: "Accept request" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("alert")).toHaveTextContent("changed in the meantime");
    await user.click(dialog.getByRole("button", { name: "Back to the booking" }));
    expect(await screen.findByText("Ill")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  });

  it("marks a trip as completed once its day has come", async () => {
    const state = serveBooking({
      status: "accepted",
      date: "2020-01-01",
      starts_at: "2020-01-01T07:00:00Z",
      ends_at: "2020-01-01T22:00:00Z",
      answer_due_at: null,
    });
    server.use(
      http.post(`${BOOKING_API}/complete`, () => {
        state.booking = { ...state.booking, status: "completed" };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Mark as completed" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Mark as completed" }),
    );
    expect(await screen.findByText(/The trip took place/)).toBeInTheDocument();
  });

  it("marks a no-show once the tour has started", async () => {
    const state = serveBooking({
      status: "accepted",
      starts_at: "2020-01-01T07:00:00Z",
      ends_at: "2020-01-01T22:00:00Z",
      answer_due_at: null,
    });
    server.use(
      http.post(`${BOOKING_API}/no-show`, () => {
        state.booking = { ...state.booking, status: "no_show", auto_complete_at: null };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText(/completes by itself on or soon after/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark no-show" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Mark as no-show" }),
    );
    expect(await screen.findByText(/The traveler didn't come/)).toBeInTheDocument();
  });

  it("cancels an accepted booking with a reason that the traveler reads", async () => {
    const state = serveBooking({
      status: "accepted",
      answer_due_at: null,
      contact_email: "mona@example.com",
    });
    let body: unknown;
    server.use(
      http.post(`${BOOKING_API}/cancel`, async ({ request }) => {
        body = await request.json();
        state.booking = {
          ...state.booking,
          status: "cancelled",
          cancelled_by: "provider",
          cancellation_reason: "The boat broke down.",
          penalty_percent: 0,
          penalty_amount: "0.00",
          contact_email: null,
        };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText(/tell the traveler first, then cancel/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel booking" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(/It costs the traveler nothing/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await dialog.findByText("Tell the traveler why.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Reason"), "The boat broke down.");
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await screen.findByText("The boat broke down.")).toBeInTheDocument();
    expect(body).toEqual({ reason: "The boat broke down." });
    const details = screen.getByRole("region", { name: "Details" });
    expect(details).toHaveTextContent("Cancelled byThe provider");
    expect(details).toHaveTextContent("PenaltyNone");
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
  });

  it("can't cancel a trip that has started, or a request that still waits", async () => {
    serveBooking({ status: "accepted", starts_at: "2020-01-01T07:00:00Z", answer_due_at: null });
    const first = renderApp(PATH);
    expect(await screen.findByRole("button", { name: "Mark no-show" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
    first.unmount();
    serveBooking();
    renderApp(PATH);
    expect(await screen.findByRole("button", { name: "Decline" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
  });

  it("shows who cancelled, the saved penalty and the terms", async () => {
    serveBooking({
      status: "cancelled",
      cancelled_by: "traveler",
      penalty_percent: 50,
      penalty_amount: "65.00",
    });
    renderApp(PATH);
    const details = await screen.findByRole("region", { name: "Details" });
    expect(details).toHaveTextContent("Cancelled byThe traveler");
    expect(details).toHaveTextContent("Penalty$65 (50%)");
    expect(screen.getByRole("region", { name: "Cancellation policy" })).toHaveTextContent(
      "Flexible",
    );
  });

  it("waits for our team when the traveler reported a problem", async () => {
    serveBooking({
      status: "accepted",
      starts_at: "2020-01-01T07:00:00Z",
      ends_at: "2020-01-01T22:00:00Z",
      answer_due_at: null,
      completion_held: true,
      auto_complete_at: null,
    });
    renderApp(PATH);
    expect(await screen.findByText(/reported a problem/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark as completed" })).not.toBeInTheDocument();
  });

  it("explains an address that is no booking, or someone else's", async () => {
    server.use(http.get(BOOKING_API, () => apiError(404, "NOT_FOUND")));
    const first = renderApp(PATH);
    const title = "We couldn't find this booking";
    expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
    first.unmount();
    renderApp("/provider/bookings/nonsense");
    expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
  });
});

it("gives a suspended provider no buttons to answer with", async () => {
  server.use(...asProvider({ approval_status: "suspended" }).handlers);
  serveBooking();
  const waiting = renderApp(PATH);
  expect(await screen.findByRole("heading", { name: /Mona Hassan/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Accept" })).not.toBeInTheDocument();
  waiting.unmount();
  serveBooking({ status: "accepted", answer_due_at: null, contact_email: "mona@example.com" });
  renderApp(PATH);
  expect(await screen.findByText(/Only our team can cancel/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
});
