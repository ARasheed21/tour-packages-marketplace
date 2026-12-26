import { fireEvent, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { ADMIN_ID, adminPage, asAdmin, makeEvent, serveList } from "@/test/admin";
import { API, apiError, makeUser } from "@/test/handlers";
import { TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";

import type { AuditVerdict } from "../api";
import { eventLines } from "./describe";
import { server } from "@/test/server";

it("tells who cancelled a booking and the penalty, and still names the old setting", () => {
  const lines = eventLines(
    makeEvent({
      action: "booking.cancelled",
      entity_type: "booking",
      changes: { status: ["accepted", "cancelled"] },
      metadata: { cancelled_by: "traveler", penalty_percent: 50, penalty_amount: "65.00" },
    }),
  );
  expect(lines).toEqual([
    "Status: accepted → cancelled",
    "Cancelled by: the traveler",
    "Penalty: 65.00 (50%)",
  ]);
  const old = makeEvent({
    action: "settings.updated",
    entity_type: "settings",
    changes: { cancellation_cutoff_hours: [24, 48] },
  });
  expect(eventLines(old)).toEqual(["Hours before a trip when cancelling ends: 24 → 48"]);
});

describe("Audit log", () => {
  beforeEach(() => server.use(...asAdmin));

  it("tells what happened in words", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent(),
        makeEvent({
          id: "e2",
          actor: null,
          actor_type: "system",
          action: "booking.rejected",
          entity_type: "booking",
          entity_id: "b1",
          changes: { status: ["pending", "rejected"] },
          reason: "no_answer",
        }),
        makeEvent({
          id: "e3",
          action: "settings.updated",
          entity_type: "settings",
          entity_id: null,
          changes: {
            max_images_per_tour: [10, 12],
            show_provider_contact_to_travelers: [false, true],
          },
        }),
        makeEvent({
          id: "e4",
          action: "provider.rejected",
          entity_type: "provider",
          entity_id: "p1",
          changes: { status: ["pending", "rejected"] },
          note: "No licence.",
        }),
        makeEvent({ id: "e5", action: "tour.teleported" }),
        makeEvent({
          id: "e7",
          action: "payout.issued",
          entity_type: "payout",
          entity_id: "po1",
          changes: { status: ["draft", "issued"] },
          metadata: {
            payout_number: "PO-2027-0001",
            payout_total: "4500.00",
            payout_currency: "EGP",
          },
        }),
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
    expect(screen.getByText("Photos per tour: 10 → 12")).toBeInTheDocument();
    expect(
      screen.getByText("Show travelers how to contact the provider: no → yes"),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Status: pending review → published")).not.toHaveLength(0);
    expect(screen.getAllByText("Status: pending → rejected")).toHaveLength(2);
    expect(screen.getByText("Reason (admins only): No licence.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ahmed Admin: tour.teleported" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Ahmed Admin sent an announcement" })).toBeVisible();
    expect(screen.getByText("Receipt: PO-2027-0001")).toBeInTheDocument();
    expect(screen.getByText(/^Total: EGP\s4,500$/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open the payout" })).toHaveAttribute(
      "href",
      "/admin/payouts/po1",
    );
    expect(screen.getAllByRole("link", { name: "Open the tour" })[0]).toHaveAttribute(
      "href",
      `/admin/tours/${TOUR_ID}`,
    );
  });

  it("tells an unanswered feature from a no", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent({
          action: "tour.features_changed",
          changes: { hotel_pickup: [null, true], pets_allowed: [false, null] },
        }),
      ]),
    );
    server.use(handler);
    renderApp("/admin/audit-log");
    expect(await screen.findByText("Hotel pickup: not answered → yes")).toBeInTheDocument();
    expect(screen.getByText("Pets allowed: no → not answered")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Ahmed Admin changed the features of a tour" }),
    ).toBeInTheDocument();
  });

  it("tells what a price was and is, and leads to the tour of a date", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent({ action: "tour.price_changed", changes: { price_per_person: ["65.00", "60"] } }),
        makeEvent({
          id: "e2",
          action: "tour_date.price_changed",
          entity_type: "tour_date",
          entity_id: "d1",
          changes: { price_per_person: [null, "80.00"] },
          metadata: { tour_id: TOUR_ID },
        }),
      ]),
    );
    server.use(handler);
    renderApp("/admin/audit-log");
    expect(await screen.findByText("Price per person: $65 → $60")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Ahmed Admin changed the price of a tour date" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Price per person: the tour's price → $80")).toBeInTheDocument();
    const links = screen.getAllByRole("link", { name: "Open the tour" });
    expect(links.map((link) => link.getAttribute("href"))).toEqual(
      Array(2).fill(`/admin/tours/${TOUR_ID}`),
    );
  });

  it("says what changed, but not the personal part", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent({
          action: "user.profile_updated",
          entity_type: "user",
          changes: { name: ["Mona", "Mona Hassan"], phone: ["[hidden]", "[hidden]"] },
        }),
        makeEvent({
          id: "e2",
          action: "user.registered",
          entity_type: "user",
          changes: null,
          metadata: { role: "provider" },
        }),
        makeEvent({
          id: "e3",
          action: "booking.created",
          entity_type: "booking",
          changes: { status: [null, "pending"] },
          metadata: { travelers: 2 },
        }),
        makeEvent({
          id: "e4",
          action: "user.suspended",
          entity_type: "user",
          changes: { status: ["active", "suspended"] },
          note: "Fake bookings",
        }),
        makeEvent({
          id: "e5",
          action: "category.updated",
          entity_type: "category",
          changes: { status: ["active", "inactive"] },
        }),
        makeEvent({
          id: "e6",
          action: "provider.approved",
          entity_type: "provider",
          changes: { status: ["suspended", "approved"] },
        }),
      ]),
    );
    server.use(handler);
    renderApp("/admin/audit-log");
    expect(
      await screen.findByRole("heading", { name: "Ahmed Admin changed their account details" }),
    ).toBeInTheDocument();
    for (const line of [
      "Name: Mona → Mona Hassan",
      "Phone: changed",
      "As a provider",
      "Status: pending",
      "2 travelers",
      "Status: active → suspended",
      "Reason (admins only): Fake bookings",
      "Status: in use → not in use",
    ])
      expect(screen.getByText(line)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Ahmed Admin signed up" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Ahmed Admin lifted the suspension of a provider" }),
    ).toBeInTheDocument();
    expect(screen.queryByText(/hidden/)).not.toBeInTheDocument();
  });

  it("shows only what people did, or the system", async () => {
    const { asked, handler } = serveList("/admin/audit-events", () => adminPage([makeEvent()]));
    server.use(handler);
    const { user, router } = renderApp("/admin/audit-log");
    const doneBy = await screen.findByLabelText("Done by");
    expect(doneBy).toHaveDisplayValue("Anyone");
    await user.selectOptions(doneBy, "The system");
    await waitFor(() => expect(asked).toHaveLength(2));
    expect(asked[1]).toBe("actor_type=system");
    expect(router.state.location.search).toBe("?by=system");
    await user.selectOptions(screen.getByLabelText("Done by"), "People");
    await waitFor(() => expect(asked).toHaveLength(3));
    expect(asked[2]).toBe("actor_type=user");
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
    await waitFor(() => expect(asked).toHaveLength(2));
  });

  it("says what a suspension did, and doesn't blame the platform for a deleted person", async () => {
    const { handler } = serveList("/admin/audit-events", () =>
      adminPage([
        makeEvent({
          actor: { id: ADMIN_ID, name: null, email: null },
          action: "provider.suspended",
          entity_type: "provider",
          changes: { status: ["approved", "suspended"] },
          metadata: {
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

  describe("Check integrity", () => {
    function serveVerdicts(...verdicts: Partial<AuditVerdict>[]) {
      const asked: (string | null)[] = [];
      server.use(
        http.get(`${API}/admin/audit-events/verify`, ({ request }) => {
          asked.push(new URL(request.url).searchParams.get("from_seq"));
          const next = verdicts[asked.length - 1];
          return HttpResponse.json({
            ok: true,
            checked: 0,
            first_bad_seq: null,
            next_from_seq: null,
            head_seq: 0,
            ...next,
          });
        }),
      );
      return asked;
    }

    beforeEach(() => {
      const { handler } = serveList("/admin/audit-events", () => adminPage([makeEvent()]));
      server.use(handler);
    });

    it("checks the whole log, a part at a time", async () => {
      const asked = serveVerdicts(
        { checked: 5000, next_from_seq: 5000, head_seq: 7001 },
        { checked: 2000, head_seq: 7001 },
      );
      renderApp("/admin/audit-log");
      fireEvent.click(await screen.findByRole("button", { name: "Check integrity" }));
      expect(await screen.findByText("All 7,000 entries check out.")).toBeInTheDocument();
      expect(screen.getByText(/Up to entry #7001/)).toBeInTheDocument();
      expect(asked).toEqual([null, "5000"]);
      expect(screen.getByRole("button", { name: "Check integrity" })).toBeEnabled();
    });

    it("points to the entry that doesn't match", async () => {
      serveVerdicts(
        { checked: 5000, next_from_seq: 5000, head_seq: 9000 },
        { ok: false, checked: 12, first_bad_seq: 5012, head_seq: 9000 },
      );
      renderApp("/admin/audit-log");
      fireEvent.click(await screen.findByRole("button", { name: "Check integrity" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Entry #5012 doesn't match its seal.",
      );
    });

    it("says when nothing is sealed yet", async () => {
      serveVerdicts({});
      renderApp("/admin/audit-log");
      fireEvent.click(await screen.findByRole("button", { name: "Check integrity" }));
      expect(await screen.findByText(/Nothing is sealed yet/)).toBeInTheDocument();
    });

    it("says when the check couldn't finish", async () => {
      server.use(http.get(`${API}/admin/audit-events/verify`, () => apiError(429, "RATE_LIMITED")));
      renderApp("/admin/audit-log");
      fireEvent.click(await screen.findByRole("button", { name: "Check integrity" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("The check couldn't finish.");
    });

    it("shows each entry's number", async () => {
      serveVerdicts({});
      renderApp("/admin/audit-log");
      fireEvent.click(await screen.findByText("Technical details"));
      expect(screen.getByText("#1")).toBeInTheDocument();
    });
  });
});
