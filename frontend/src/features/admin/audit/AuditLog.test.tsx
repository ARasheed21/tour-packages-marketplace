import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { ADMIN_ID, adminPage, asAdmin, makeEvent, serveList } from "@/test/admin";
import { API, makeUser } from "@/test/handlers";
import { TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Audit log", () => {
  beforeEach(() => server.use(...asAdmin));

  it("tells what happened in words", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent(),
        makeEvent({
          id: "e2",
          actor: null,
          action: "booking.rejected",
          entity_type: "booking",
          entity_id: "b1",
          metadata: { from: "pending", to: "rejected", reason: "no_answer" },
        }),
        makeEvent({
          id: "e3",
          action: "settings.updated",
          entity_type: "settings",
          entity_id: null,
          metadata: {
            changes: {
              max_images_per_tour: [10, 12],
              show_provider_contact_to_travelers: [false, true],
            },
          },
        }),
        makeEvent({
          id: "e4",
          action: "provider.rejected",
          entity_type: "provider",
          entity_id: "p1",
          metadata: { from: "pending", to: "rejected", reason: "No licence." },
        }),
        makeEvent({ id: "e5", action: "tour.teleported" }),
        makeEvent({
          id: "e6",
          action: "announcement.published",
          entity_type: "announcement",
          metadata: { audience: "travelers" },
        }),
      ]),
    );
    server.use(handler);
    renderApp("/admin/audit-log");
    expect(
      await screen.findByRole("heading", { name: "Ahmed Admin approved a tour" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "A booking request was closed automatically" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Nobody answered in time.")).toBeInTheDocument();
    expect(screen.getByText("Photos per tour: 10, now 12")).toBeInTheDocument();
    expect(
      screen.getByText("Show travelers how to contact the provider: no, now yes"),
    ).toBeInTheDocument();
    expect(screen.getByText("Reason: No licence.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ahmed Admin: tour.teleported" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Ahmed Admin sent an announcement" })).toBeVisible();
    expect(screen.getAllByRole("link", { name: "Open the tour" })[0]).toHaveAttribute(
      "href",
      `/admin/tours/${TOUR_ID}`,
    );
  });

  it("finds what one person did, by kind and by day", async () => {
    const { asked, handler } = serveList("/admin/audit-events", () => adminPage([makeEvent()]));
    server.use(
      handler,
      http.get(`${API}/admin/users/${ADMIN_ID}`, () =>
        HttpResponse.json(makeUser({ id: ADMIN_ID, role: "admin", name: "Ahmed Admin" })),
      ),
    );
    const { user } = renderApp(`/admin/audit-log?actor=${ADMIN_ID}&type=nonsense`);
    expect(await screen.findByText("What Ahmed Admin did")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("About"), "Tours");
    await user.type(screen.getByLabelText("From"), "2026-12-10");
    await user.tab();
    await user.type(screen.getByLabelText("To"), "2026-12-11");
    await user.tab();

    // The days are the admin's own, so they begin at midnight here and not in UTC.
    const from = new Date(2026, 11, 10).toISOString();
    const end = new Date(2026, 11, 11, 23, 59, 59, 999).toISOString();
    await waitFor(() => expect(asked).toHaveLength(4));
    const last = new URLSearchParams(asked[3]);
    expect(Object.fromEntries(last)).toEqual({
      entity_type: "tour",
      actor_id: ADMIN_ID,
      created_from: from,
      created_to: end,
    });
  });

  it("takes a day from the calendar at once, and the typed one when it is complete", async () => {
    const { asked, handler } = serveList("/admin/audit-events", () => adminPage([makeEvent()]));
    server.use(handler);
    const { router } = renderApp("/admin/audit-log");
    const to = await screen.findByLabelText("To");
    to.focus();
    for (const value of ["0002-12-11", "0202-12-11", "2026-12-11"])
      fireEvent.change(to, { target: { value } });
    await waitFor(() => expect(router.state.location.search).toBe("?to=2026-12-11"));
    expect(screen.getByLabelText("To")).toHaveFocus();
    expect(asked).toHaveLength(2);
  });

  it("says what a suspension did, and doesn't blame the platform for a deleted person", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent({
          actor: { id: ADMIN_ID, name: null, email: null },
          action: "provider.suspended",
          entity_type: "provider",
          metadata: {
            from: "approved",
            to: "suspended",
            unpublished_tour_ids: ["a", "b"],
            rejected_booking_ids: ["c"],
          },
        }),
      ]),
    );
    server.use(handler);
    renderApp("/admin/audit-log");
    expect(
      await screen.findByRole("heading", { name: "Somebody suspended a provider" }),
    ).toBeInTheDocument();
    expect(screen.getByText("2 tours went offline, 1 request was closed")).toBeInTheDocument();
  });

  it("ignores days that make no sense", async () => {
    const { asked, handler } = serveList("/admin/audit-events", () => adminPage([makeEvent()]));
    server.use(handler);
    renderApp("/admin/audit-log?from=0001-01-01&to=9999-12-31");
    expect(await screen.findByText("1 entry")).toBeInTheDocument();
    expect(asked).toEqual([""]);
  });
});
