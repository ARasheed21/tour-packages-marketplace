import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import {
  adminPage,
  asAdmin,
  makeAdminBooking,
  makeAdminProvider,
  makeAdminTour,
  PROVIDER_ID,
  serveList,
  TRAVELER_ID,
} from "@/test/admin";
import { API } from "@/test/handlers";
import { OWN_BOOKING_ID, TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Booking = ReturnType<typeof makeAdminBooking>;
const PATH = `/admin/bookings/${OWN_BOOKING_ID}`;

/** The booking page, and what the API is asked to make of the booking. */
function serveBooking(overrides: Partial<Booking>) {
  let booking = makeAdminBooking(overrides);
  const sent: unknown[] = [];
  server.use(
    http.get(`${API}/admin/bookings/${OWN_BOOKING_ID}`, () => HttpResponse.json(booking)),
    http.patch(`${API}/admin/bookings/${OWN_BOOKING_ID}`, async ({ request }) => {
      const body = (await request.json()) as { status: Booking["status"]; reason?: string };
      sent.push(body);
      booking = { ...booking, status: body.status, cancellation_reason: body.reason ?? null };
      return HttpResponse.json(booking);
    }),
  );
  return sent;
}

describe("Bookings for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  it("narrows the list down by tour, provider, date and state", async () => {
    const { asked, handler } = serveList("/admin/bookings", () => adminPage([makeAdminBooking()]));
    server.use(
      handler,
      http.get(`${API}/admin/tours/${TOUR_ID}`, () => HttpResponse.json(makeAdminTour())),
      http.get(`${API}/admin/providers/${PROVIDER_ID}`, () =>
        HttpResponse.json(makeAdminProvider()),
      ),
    );
    const { user, router } = renderApp(
      `/admin/bookings?tour=${TOUR_ID}&provider=${PROVIDER_ID}&from=2026-02-31`,
    );
    expect(
      await screen.findByText("Bookings of Valley of the Kings, Nile Trips"),
    ).toBeInTheDocument();
    expect(await screen.findByText("Mona Hassan, with Nile Trips")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Tour date from"), "2026-12-01");
    await user.tab();
    await user.click(screen.getByRole("link", { name: "Accepted" }));
    await user.click(screen.getByRole("link", { name: "Show all" }));
    await waitFor(() =>
      expect(asked).toEqual([
        `provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}`,
        `provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}&date_from=2026-12-01`,
        `status=accepted&provider_id=${PROVIDER_ID}&tour_id=${TOUR_ID}&date_from=2026-12-01`,
        "status=accepted&date_from=2026-12-01",
      ]),
    );
    expect(router.state.location.search).toBe("?from=2026-12-01&status=accepted");
  });

  it("cancels a booking with a reason that both sides read", async () => {
    const sent = serveBooking({ status: "accepted", contact_phone: "+20 100 000 0000" });
    const { user } = renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "Mona Hassan, 2 travelers" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Nile Trips" })).toHaveAttribute(
      "href",
      `/admin/providers/${PROVIDER_ID}`,
    );
    expect(screen.getByRole("link", { name: "Mona Hassan" })).toHaveAttribute(
      "href",
      `/admin/users/${TRAVELER_ID}`,
    );
    expect(screen.queryByRole("button", { name: "Mark as completed" })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Cancel booking" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await dialog.findByText("Write why it is cancelled.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Reason"), "The boat broke down.");
    await user.click(dialog.getByRole("button", { name: "Cancel booking" }));
    expect(await screen.findByText("The boat broke down.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel booking" })).not.toBeInTheDocument();
    expect(sent).toEqual([{ status: "cancelled", reason: "The boat broke down." }]);
  });

  it("completes a trip that took place", async () => {
    const sent = serveBooking({
      status: "accepted",
      date: "2026-01-10",
      starts_at: "2026-01-10T07:00:00Z",
    });
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Mark as completed" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Mark as completed" }));
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    expect(sent).toEqual([{ status: "completed" }]);
  });
});
