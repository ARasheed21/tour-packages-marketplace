import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import { API, apiError, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Preference = components["schemas"]["PreferenceOut"];

const START: Preference[] = [
  { category: "account", email: true, locked: true },
  { category: "bookings", email: true, locked: false },
  { category: "reminders", email: false, locked: false },
];

/** Keeps the choices, and notes what was sent. */
function servePreferences() {
  let items = START;
  const sent: unknown[] = [];
  server.use(
    http.get(`${API}/me/notification-preferences`, () => HttpResponse.json({ items })),
    http.put(`${API}/me/notification-preferences`, async ({ request }) => {
      const body = (await request.json()) as { items: Pick<Preference, "category" | "email">[] };
      sent.push(body);
      items = items.map((item) => ({
        ...item,
        ...body.items.find(({ category }) => category === item.category),
      }));
      return HttpResponse.json({ items });
    }),
  );
  return sent;
}

describe("Notification settings", () => {
  beforeEach(() => server.use(...signedInAs(makeUser())));

  it("has a switch for each kind, and one that is always on", async () => {
    servePreferences();
    renderApp("/notifications/settings");
    const account = await screen.findByRole("switch", { name: "Your account" });
    expect(account).toBeChecked();
    expect(account).toBeDisabled();
    expect(account).toHaveAccessibleDescription(/Always on/);
    expect(screen.getByRole("switch", { name: "Bookings" })).toBeChecked();
    expect(screen.getByRole("switch", { name: "Reminders" })).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
  });

  it("saves only what changed, and says so", async () => {
    const sent = servePreferences();
    const { user } = renderApp("/notifications/settings");
    const bookings = await screen.findByRole("switch", { name: "Bookings" });
    await user.click(bookings);
    const save = screen.getByRole("button", { name: "Save changes" });
    await user.click(save);
    const done = await screen.findByText("Your choices are saved.");
    expect(done.closest("[role=status]")).toHaveFocus();
    expect(sent).toEqual([{ items: [{ category: "bookings", email: false }] }]);
    expect(bookings).not.toBeChecked();
    expect(save).toBeDisabled();

    await user.click(bookings);
    expect(screen.queryByText("Your choices are saved.")).not.toBeInTheDocument();
  });

  it("shows why it wasn't saved, and keeps the choice", async () => {
    servePreferences();
    server.use(
      http.put(`${API}/me/notification-preferences`, () =>
        apiError(422, "PREFERENCE_LOCKED", { category: "bookings" }),
      ),
    );
    const { user } = renderApp("/notifications/settings");
    const bookings = await screen.findByRole("switch", { name: "Bookings" });
    await user.click(bookings);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Emails of this kind can't be turned on or off.",
    );
    expect(bookings).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("is one click from the inbox", async () => {
    servePreferences();
    const { user, router } = renderApp("/notifications");
    await user.click(await screen.findByRole("link", { name: "Email settings" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/notifications/settings"));
    expect(await screen.findByRole("heading", { name: "Email settings" })).toBeInTheDocument();
  });
});
