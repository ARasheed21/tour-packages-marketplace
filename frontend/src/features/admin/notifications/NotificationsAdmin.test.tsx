import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import {
  adminPage,
  asAdmin,
  makeDelivery,
  NOTIFICATION_ID,
  serveList,
  TRAVELER_ID,
} from "@/test/admin";
import { API, apiError, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Schemas = components["schemas"];

const NOTIFICATION: Schemas["AdminNotificationOut"] = {
  id: NOTIFICATION_ID,
  recipient_id: TRAVELER_ID,
  type: "booking_accepted",
  category: "bookings",
  title: "Booking accepted",
  body: "Valley of the Kings is confirmed for 2 travelers.",
  link: "/account/bookings/b1",
  in_app: true,
  read_at: null,
  source_event_id: null,
  created_at: "2026-12-18T10:00:00Z",
  deliveries: [makeDelivery()],
  attempts: [
    {
      delivery_id: "d1",
      attempt: 1,
      provider: "gmail_script",
      outcome: "quota",
      error_code: "daily_limit",
      started_at: "2026-12-18T10:00:01Z",
      finished_at: "2026-12-18T10:00:02Z",
    },
    {
      delivery_id: "d1",
      attempt: 1,
      provider: "mailjet",
      outcome: "transient",
      error_code: "http_500",
      started_at: "2026-12-18T10:00:02Z",
      finished_at: "2026-12-18T10:00:03Z",
    },
  ],
};

const EVENT: Schemas["AdminEventOut"] = {
  id: "ev1",
  type: "BookingCreated",
  version: 1,
  status: "dead",
  attempts: 5,
  last_error: "TemplateError: booking_created.body",
  created_at: "2026-12-18T10:00:00Z",
  processed_at: null,
  actor_id: TRAVELER_ID,
};

beforeEach(() => server.use(...asAdmin));

describe("Deliveries", () => {
  it("shows what was sent to whom, and filters it by what is chosen", async () => {
    const { asked, handler } = serveList("/admin/notifications", () =>
      adminPage([
        makeDelivery(),
        makeDelivery({ id: "d2", type: "something_new", channel: "in_app", status: "sent" }),
        makeDelivery({
          id: "d3",
          type: "tour_approved",
          status: "skipped",
          skip_reason: "preference_off",
        }),
      ]),
    );
    server.use(handler);
    const { user, router } = renderApp("/admin/notifications");
    await screen.findByRole("button", { name: "Booking accepted" });
    const [row] = screen.getAllByRole("article");
    expect(row).toHaveTextContent("Gave up");
    expect(row).toHaveTextContent("Email to m***@example.com");
    expect(row).toHaveTextContent("6 attempts, last error: http_500");
    expect(screen.getByRole("button", { name: "Something new" })).toBeInTheDocument();
    expect(screen.getByText(/turned these emails off/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Status"), "Gave up");
    await user.selectOptions(screen.getByLabelText("Channel"), "Email");
    await user.selectOptions(screen.getByLabelText("About"), "Booking accepted");
    await waitFor(() =>
      expect(asked.at(-1)).toBe("status=dead&channel=email&type=booking_accepted"),
    );
    expect(router.state.location.search).toBe("?status=dead&channel=email&type=booking_accepted");
  });

  it("offers another try only for emails that failed", async () => {
    server.use(
      serveList("/admin/notifications", () =>
        adminPage([
          makeDelivery({ id: "d1", status: "dead" }),
          makeDelivery({ id: "d2", status: "failed", next_attempt_at: "2026-12-19T13:00:00Z" }),
          makeDelivery({ id: "d3", status: "sent" }),
          makeDelivery({ id: "d4", status: "skipped" }),
          // Only an email can be sent again.
          makeDelivery({ id: "d5", status: "dead", channel: "in_app" }),
          // The address of an old one is gone.
          makeDelivery({ id: "d6", status: "dead", address_masked: null }),
        ]),
      ).handler,
    );
    renderApp("/admin/notifications");
    expect(await screen.findAllByRole("button", { name: /^Retry/ })).toHaveLength(2);
  });

  it("opens one with every attempt, and gives the keyboard back", async () => {
    server.use(
      serveList("/admin/notifications", () => adminPage([makeDelivery()])).handler,
      http.get(`${API}/admin/notifications/${NOTIFICATION_ID}`, () =>
        HttpResponse.json(NOTIFICATION),
      ),
    );
    const { user } = renderApp("/admin/notifications");
    const opener = await screen.findByRole("button", { name: "Booking accepted" });
    await user.click(opener);
    const drawer = within(await screen.findByRole("dialog", { name: "Booking accepted" }));
    expect(await drawer.findByText(NOTIFICATION.body)).toBeInTheDocument();
    const attempts = drawer.getAllByRole("listitem");
    expect(attempts).toHaveLength(2);
    expect(attempts[0]).toHaveTextContent(/gmail_script.*Over the daily limit.*daily_limit/);
    expect(attempts[1]).toHaveTextContent(/mailjet.*Failed for now.*http_500/);
    expect(drawer.getByRole("link", { name: "Open the account" })).toHaveAttribute(
      "href",
      `/admin/users/${TRAVELER_ID}`,
    );
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it("retries one, and loads the list again", async () => {
    let status: Schemas["DeliveryStatus"] = "dead";
    const { asked, handler } = serveList("/admin/notifications", () =>
      adminPage([makeDelivery({ status })]),
    );
    server.use(
      handler,
      http.post(`${API}/admin/notifications/${NOTIFICATION_ID}/retry`, () => {
        status = "pending";
        return HttpResponse.json(NOTIFICATION);
      }),
    );
    const { user } = renderApp("/admin/notifications");
    await user.click(await screen.findByRole("button", { name: "Retry: Booking accepted" }));
    await user.click(await screen.findByRole("button", { name: "Send again" }));
    expect(await screen.findByText("Waiting", { selector: "article *" })).toBeInTheDocument();
    expect(asked).toHaveLength(2);
    expect(screen.queryByRole("button", { name: /^Retry/ })).not.toBeInTheDocument();
    expect(screen.getByText("1 delivery")).toHaveFocus();
  });

  it("explains when there is nothing left to retry", async () => {
    server.use(
      serveList("/admin/notifications", () => adminPage([makeDelivery()])).handler,
      http.post(`${API}/admin/notifications/${NOTIFICATION_ID}/retry`, () =>
        apiError(409, "NOTHING_TO_RETRY"),
      ),
    );
    const { user } = renderApp("/admin/notifications");
    await user.click(await screen.findByRole("button", { name: "Retry: Booking accepted" }));
    await user.click(await screen.findByRole("button", { name: "Send again" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "There is no failed email left to send again.",
    );
  });
});

describe("Dead events", () => {
  it("lists them with the error, and retries one", async () => {
    let events = [EVENT];
    const { asked, handler } = serveList("/admin/events", () => adminPage(events));
    server.use(
      handler,
      http.post(`${API}/admin/events/ev1/retry`, () => {
        events = [];
        return HttpResponse.json({ ...EVENT, status: "pending" });
      }),
    );
    const { user } = renderApp("/admin/notifications");
    await user.click(await screen.findByRole("link", { name: "Dead events" }));
    expect(await screen.findByRole("heading", { name: "BookingCreated" })).toBeInTheDocument();
    expect(screen.getByText(/TemplateError: booking_created\.body/)).toBeInTheDocument();
    expect(asked).toEqual(["status=dead"]);

    await user.click(screen.getByRole("button", { name: "Retry: BookingCreated" }));
    await user.click(await screen.findByRole("button", { name: "Process again" }));
    expect(await screen.findByRole("heading", { name: "No dead events yet" })).toBeInTheDocument();
  });
});

describe("Announcement", () => {
  /** Notes what was sent. */
  function serveAnnouncements() {
    const sent: unknown[] = [];
    server.use(
      http.post(`${API}/admin/announcements`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ id: "a1" }, { status: 202 });
      }),
    );
    return sent;
  }

  beforeEach(() => server.use(serveList("/admin/notifications", () => adminPage([])).handler));

  it("asks first, naming who gets it, and sends it once", async () => {
    const sent = serveAnnouncements();
    const { user } = renderApp("/admin/notifications?tab=announcement");
    await user.type(await screen.findByLabelText("Title"), " Holiday hours ");
    await user.type(screen.getByLabelText("Message"), "We answer more slowly.");
    await user.selectOptions(screen.getByLabelText("Who gets it"), "All providers");
    await user.click(screen.getByRole("button", { name: "Send announcement" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Send to all providers?" }));
    expect(dialog.getByText("Holiday hours")).toBeInTheDocument();
    expect(sent).toEqual([]);

    await user.click(dialog.getByRole("button", { name: "Send to all providers" }));
    const done = await screen.findByText("The announcement is on its way to all providers.");
    await waitFor(() => expect(done.closest("[role=status]")).toHaveFocus());
    expect(sent).toEqual([
      { title: "Holiday hours", body: "We answer more slowly.", audience: "providers" },
    ]);
    expect(screen.getByLabelText("Title")).toHaveValue("");
  });

  it("sends nothing when somebody thinks again", async () => {
    const sent = serveAnnouncements();
    const { user } = renderApp("/admin/notifications?tab=announcement");
    await user.type(await screen.findByLabelText("Title"), "Holiday hours");
    await user.type(screen.getByLabelText("Message"), "We answer more slowly.");
    await user.selectOptions(screen.getByLabelText("Who gets it"), "Everyone");
    await user.click(screen.getByRole("button", { name: "Send announcement" }));
    await user.click(await screen.findByRole("button", { name: "Not now" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(sent).toEqual([]);
    expect(screen.getByLabelText("Title")).toHaveValue("Holiday hours");
  });

  it("checks the fields, and has nobody chosen beforehand", async () => {
    serveAnnouncements();
    const { user } = renderApp("/admin/notifications?tab=announcement");
    await user.click(await screen.findByRole("button", { name: "Send announcement" }));
    expect(await screen.findByText("Enter a title.")).toBeInTheDocument();
    expect(screen.getByText("Enter a message.")).toBeInTheDocument();
    expect(screen.getByText("Choose who gets it.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("warns that it may have been sent when the answer got lost", async () => {
    server.use(http.post(`${API}/admin/announcements`, () => HttpResponse.error()));
    const { user } = renderApp("/admin/notifications?tab=announcement");
    await user.type(await screen.findByLabelText("Title"), "Holiday hours");
    await user.type(screen.getByLabelText("Message"), "We answer more slowly.");
    await user.selectOptions(screen.getByLabelText("Who gets it"), "All travelers");
    await user.click(screen.getByRole("button", { name: "Send announcement" }));
    await user.click(await screen.findByRole("button", { name: "Send to all travelers" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/may have been sent.*audit log/);
  });

  it("keeps the draft while the admin looks at another tab", async () => {
    serveAnnouncements();
    const { user } = renderApp("/admin/notifications?tab=announcement");
    await user.type(await screen.findByLabelText("Title"), "Holiday hours");
    await user.click(screen.getByRole("link", { name: "Deliveries" }));
    expect(await screen.findByRole("heading", { name: "No deliveries yet" })).toBeInTheDocument();
    expect(screen.getByLabelText("Title")).not.toBeVisible();
    await user.click(screen.getByRole("link", { name: "Announcement" }));
    expect(screen.getByLabelText("Title")).toHaveValue("Holiday hours");
  });
});

it("has a place in the admin area, for admins only", async () => {
  server.use(serveList("/admin/notifications", () => adminPage([])).handler);
  renderApp("/admin/notifications");
  const strip = within(await screen.findByRole("navigation", { name: "Admin" }));
  expect(strip.getByRole("link", { name: "Notifications" })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

it.each(["traveler", "provider"] as const)("keeps a %s out", async (role) => {
  server.use(...signedInAs(makeUser({ role })));
  const { router, user } = renderApp("/admin/notifications");
  await waitFor(() => expect(router.state.location.pathname).toBe("/forbidden"));
  // The new page takes the keyboard focus, which would close a menu that is already open.
  await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
  await user.click(await screen.findByRole("button", { name: /^Account menu/ }));
  for (const link of await screen.findAllByRole("menuitem"))
    expect(link.getAttribute("href") ?? "").not.toContain("/admin");
  expect(screen.queryByRole("navigation", { name: "Admin" })).not.toBeInTheDocument();
});
