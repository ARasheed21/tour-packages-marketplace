import { act, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { refreshSession } from "@/auth/session";
import { BOOKING_ID, makeBooking } from "@/test/bookings";
import { MODERATE } from "@/test/cancellation";
import { API, apiError, makeUser, page, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Booking = ReturnType<typeof makeBooking>;
const PATH = `/account/bookings/${BOOKING_ID}`;

/** A booking that the test can change, as the provider would. */
function serveBooking(overrides: Partial<Booking> = {}) {
  const state = { booking: makeBooking(overrides) };
  server.use(http.get(`${API}/bookings/${BOOKING_ID}`, () => HttpResponse.json(state.booking)));
  return state;
}

beforeEach(() => server.use(...signedInAs(makeUser())));

describe("My bookings", () => {
  it("lists bookings, filters by status and loads more", async () => {
    const asked: string[] = [];
    server.use(
      http.get(`${API}/me/bookings`, ({ request }) => {
        const query = new URL(request.url).searchParams;
        asked.push(`${query.get("status")}/${query.get("cursor")}`);
        if (query.get("status") === "cancelled") return HttpResponse.json(page([]));
        return query.get("cursor")
          ? HttpResponse.json(
              page([
                makeBooking({
                  id: "2",
                  status: "completed",
                  tour: { id: "t", title: "Old Cairo", slug: "s" },
                }),
              ]),
            )
          : HttpResponse.json(page([makeBooking()], "next"));
      }),
    );
    const { user } = renderApp("/account/bookings");

    const first = await screen.findByRole("article");
    for (const text of ["Waiting for an answer", "Nile Adventures", "2 travelers", "$130"])
      expect(first).toHaveTextContent(text);
    await user.click(screen.getByRole("button", { name: "Load more bookings" }));
    const second = await screen.findByRole("link", { name: "Old Cairo" });
    expect(second).toHaveFocus();
    expect(screen.getByText("Write a review")).toBeInTheDocument();

    const filter = screen.getByRole("navigation", { name: "Filter bookings" });
    await user.click(within(filter).getByRole("link", { name: "Cancelled" }));
    expect(await screen.findByRole("heading", { name: "No bookings here" })).toBeInTheDocument();
    expect(asked).toEqual(["null/null", "null/next", "cancelled/null"]);
  });

  it("invites a new traveler to look for a tour", async () => {
    renderApp("/account/bookings?status=nonsense");
    expect(await screen.findByRole("heading", { name: "No bookings yet" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Find a tour" })).toHaveAttribute("href", "/tours");
  });
});

describe("Confirmation", () => {
  it("moves on to the booking once it is answered", async () => {
    serveBooking({ status: "accepted" });
    const { router } = renderApp(`${PATH}/confirmation`);
    await screen.findByText("Accepted");
    expect(router.state.location.pathname).toBe(PATH);
  });
});

describe("Booking page", () => {
  it("shows an accepted booking with the provider's contact and message", async () => {
    serveBooking({
      status: "accepted",
      provider_note: "Meet us at 8.",
      provider: {
        id: "p1",
        business_name: "Nile Adventures",
        contact_email: "office@nile.example",
        phone: "+20 (95) 12",
      },
    });
    renderApp(PATH);
    const contact = await screen.findByRole("region", { name: "Contact Nile Adventures" });
    expect(within(contact).getByRole("link", { name: "office@nile.example" })).toHaveAttribute(
      "href",
      "mailto:office@nile.example",
    );
    expect(within(contact).getByRole("link", { name: "+20 (95) 12" })).toHaveAttribute(
      "href",
      "tel:+209512",
    );
    expect(screen.getByText("Meet us at 8.")).toBeInTheDocument();
    expect(screen.getByText(/You can cancel for free until Sat, Dec 19, 2099/)).toBeInTheDocument();
  });

  it("shows the start on the tour's clock, and on the visitor's when it differs", async () => {
    const options = new Intl.DateTimeFormat().resolvedOptions();
    vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockReturnValue({
      ...options,
      timeZone: "America/New_York",
    });
    // 9:00 in Cairo is 2:00 in New York.
    serveBooking({ starts_at: "2099-12-20T07:00:00Z", time_zone: "Africa/Cairo" });
    renderApp(PATH);
    expect(await screen.findByText("Sun, Dec 20, 2099, 9:00 AM (Cairo time)")).toBeInTheDocument();
    expect(screen.getByText("Sun, Dec 20, 2099, 2:00 AM your time")).toBeInTheDocument();
  });

  it("reports a problem with a trip that has started", async () => {
    const state = serveBooking({
      status: "accepted",
      starts_at: "2020-01-01T07:00:00Z",
      auto_complete_at: "2099-01-04T22:00:00Z",
    });
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/report-problem`, async ({ request }) => {
        const body = (await request.json()) as { note: string };
        sent.push(body);
        state.booking = {
          ...state.booking,
          completion_held: true,
          completion_hold_note: body.note,
          auto_complete_at: null,
        };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Report a problem" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Send to our team" }));
    expect(await dialog.findByText("Tell us what went wrong.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("What went wrong?"), "The guide never came.");
    await user.click(dialog.getByRole("button", { name: "Send to our team" }));
    await waitFor(() => expect(sent).toEqual([{ note: "The guide never came." }]));
    expect(await screen.findByText("The guide never came.")).toBeInTheDocument();
    expect(screen.getByText(/Our team is looking at it/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report a problem" })).not.toBeInTheDocument();
  });

  it("cancels with a reason after asking", async () => {
    const state = serveBooking();
    let body: unknown;
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, async ({ request }) => {
        body = await request.json();
        state.booking = makeBooking({
          status: "cancelled",
          cancelled_at: "2026-12-13T11:00:00Z",
          cancellation_reason: "Plans changed",
        });
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = await screen.findByRole("dialog", { name: "Cancel this booking?" });
    await user.type(within(dialog).getByLabelText(/Reason/), "Plans changed");
    await user.click(within(dialog).getByRole("button", { name: "Cancel booking" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(body).toEqual({ reason: "Plans changed", confirmed_penalty: "0.00" });
    expect(screen.getByText("Reason for cancelling")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "See other dates" })).toBeInTheDocument();
    // The keyboard carries on at the new status.
    expect(document.activeElement).toHaveTextContent("Your places were released.");
  });

  it("stays open while cancelling, and returns to the button when nothing changed", async () => {
    serveBooking();
    let finish: () => void = () => undefined;
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, async () => {
        await new Promise<void>((resolve) => (finish = resolve));
        return apiError(500, "INTERNAL_ERROR");
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel booking" }));
    expect(within(dialog).getByRole("button", { name: "Keep booking" })).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(dialog).toBeInTheDocument();
    finish();
    expect(await within(dialog).findByRole("alert")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Keep booking" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Cancel booking" })).toHaveFocus(),
    );
  });

  it("starts afresh when another person signs in", async () => {
    serveBooking({ contact_name: "Mona Hassan" });
    renderApp(PATH);
    await screen.findByText("Mona Hassan");
    server.use(
      http.get(`${API}/bookings/${BOOKING_ID}`, () => apiError(404, "NOT_FOUND")),
      ...signedInAs(makeUser({ id: "another", email: "omar@example.com" })),
    );
    await act(() => refreshSession());
    expect(
      await screen.findByRole("heading", { name: "We couldn't find this booking" }),
    ).toBeInTheDocument();
    expect(screen.queryByText("Mona Hassan")).not.toBeInTheDocument();
  });

  it("explains a booking the provider answered while the window was open", async () => {
    const state = serveBooking();
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, () => {
        state.booking = makeBooking({ status: "rejected", provider_note: "We are full." });
        return apiError(409, "INVALID_STATE_TRANSITION");
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Cancel booking" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("has changed");
    expect(within(dialog).queryByRole("button", { name: "Cancel booking" })).toBeNull();
    await user.click(within(dialog).getByRole("button", { name: "Back to the booking" }));
    expect(await screen.findByText("We are full.")).toBeInTheDocument();
    expect(screen.getByText("Not accepted")).toBeInTheDocument();
  });

  it("doesn't offer to cancel once the tour has started", async () => {
    serveBooking({
      status: "accepted",
      starts_at: "2020-01-01T07:00:00Z",
      cancellation_now: null,
    });
    renderApp(PATH);
    expect(await screen.findByText("Accepted")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
  });

  it("shows the terms with their real moments and amounts", async () => {
    serveBooking({ status: "accepted", cancellation_terms: MODERATE });
    renderApp(PATH);
    const terms = await screen.findByRole("region", { name: "Cancellation policy" });
    expect(
      within(terms)
        .getAllByRole("row")
        .map((row) => row.textContent),
    ).toEqual([
      "When you cancelPenalty",
      "Until Sun, Dec 13, 2099, 9:00 AM (Cairo time)Free",
      "After that, until Sat, Dec 19, 2099, 9:00 AM (Cairo time)$65 (50%)",
      "After that, until the start$130 (100%)",
    ]);
  });

  it("says that cancelling is free when our team moved the start", async () => {
    serveBooking({ status: "accepted", free_cancellation: true });
    renderApp(PATH);
    expect(await screen.findByText(/Our team moved the start of this tour/)).toBeInTheDocument();
  });

  it("asks again with the new amount when the penalty went up meanwhile", async () => {
    const state = serveBooking({ status: "accepted", cancellation_terms: MODERATE });
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, async ({ request }) => {
        sent.push(await request.json());
        const penalty = { penalty_percent: 50, penalty_amount: "65.00" };
        if (sent.length === 1) {
          state.booking = {
            ...state.booking,
            cancellation_now: { ...penalty, applies_until: null },
          };
          return apiError(409, "CANCELLATION_PENALTY_CHANGED", penalty);
        }
        state.booking = {
          ...state.booking,
          ...penalty,
          status: "cancelled",
          cancelled_by: "traveler",
          cancellation_now: null,
        };
        return HttpResponse.json(state.booking);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText("Cancelling is free now.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText(/Reason/), "Ill");
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));

    // Nothing is cancelled yet, and what was typed is still there.
    expect(await dialog.findByRole("alert")).toHaveTextContent("The penalty has changed");
    const amount = "Penalty under this policy: $65 (50%). Nothing is charged on this website.";
    expect(dialog.getByText(amount)).toBeInTheDocument();
    expect(dialog.getByLabelText(/Reason/)).toHaveValue("Ill");
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toEqual([
      { reason: "Ill", confirmed_penalty: "0.00" },
      { reason: "Ill", confirmed_penalty: "65.00" },
    ]);
    expect(screen.getByText(/^You cancelled this booking\./)).toHaveTextContent(amount);
  });

  it("sends no amount to an API that doesn't know penalties yet", async () => {
    serveBooking({ cancellation_now: undefined, cancellation_terms: undefined });
    let body: unknown;
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/cancel`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeBooking({ status: "cancelled" }));
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Cancel booking" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    await waitFor(() => expect(body).toEqual({ reason: null }));
  });

  it.each([PATH, "/account/bookings/not-an-id"])(
    "handles a booking that isn't there",
    async (path) => {
      server.use(http.get(`${API}/bookings/*`, () => apiError(404, "NOT_FOUND")));
      renderApp(path);
      expect(
        await screen.findByRole("heading", { name: "We couldn't find this booking" }),
      ).toBeInTheDocument();
    },
  );
});

describe("Review", () => {
  const review = {
    id: "r1",
    booking_id: BOOKING_ID,
    tour_id: "t",
    rating: 4,
    comment: "Great guide.",
    status: "visible" as const,
    created_at: "2026-12-13T12:00:00Z",
  };

  it("needs stars, then sends and shows the review", async () => {
    const state = serveBooking({ status: "completed", date: "2026-12-01" });
    let body: unknown;
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/reviews`, async ({ request }) => {
        body = await request.json();
        state.booking = { ...state.booking, review };
        return HttpResponse.json(review, { status: 201 });
      }),
    );
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText(/Comment/), "Great guide.");
    await user.click(screen.getByRole("button", { name: "Send review" }));
    expect(await screen.findByText("Choose 1 to 5 stars.")).toBeInTheDocument();
    expect(body).toBeUndefined();

    await user.click(screen.getByRole("radio", { name: "4 stars, very good" }));
    await user.click(screen.getByRole("button", { name: "Send review" }));
    expect(await screen.findByText("4 out of 5 stars")).toBeInTheDocument();
    expect(body).toEqual({ rating: 4, comment: "Great guide." });
    expect(screen.getByText("Thank you for your review.").parentElement).toHaveFocus();
  });

  it("shows the review that was already sent from another tab", async () => {
    const state = serveBooking({ status: "completed" });
    server.use(
      http.post(`${API}/bookings/${BOOKING_ID}/reviews`, () => {
        state.booking = { ...state.booking, review: { ...review, status: "hidden" as never } };
        return apiError(409, "REVIEW_ALREADY_EXISTS");
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("radio", { name: "1 star, poor" }));
    await user.click(screen.getByRole("button", { name: "Send review" }));
    expect(await screen.findByText("Great guide.")).toBeInTheDocument();
    expect(screen.getByText(/Our team has hidden this review/)).toBeInTheDocument();
  });
});
