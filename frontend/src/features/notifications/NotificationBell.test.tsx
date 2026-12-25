import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, makeNotification, makeUser, serveInbox, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const bell = (name: string | RegExp) => screen.findByRole("button", { name });

function unread(count: number) {
  return Array.from({ length: count }, (_, i) =>
    makeNotification({ id: `n${i}`, title: `News ${i}` }),
  );
}

describe("Notification bell", () => {
  beforeEach(() => server.use(...signedInAs(makeUser())));

  it("shows how many are unread", async () => {
    server.use(...serveInbox(unread(3)).handlers);
    renderApp();
    expect(await bell("Notifications, 3 unread")).toHaveTextContent("3");
  });

  it("stops counting above 9, but says the number", async () => {
    server.use(...serveInbox(unread(12)).handlers);
    renderApp();
    expect(await bell("Notifications, 9+ unread")).toHaveTextContent("9+");
  });

  it("has no badge when everything is read", async () => {
    server.use(...serveInbox([makeNotification({ read_at: "2026-12-19T11:00:00Z" })]).handlers);
    const { user } = renderApp();
    const button = await bell("Notifications");
    expect(button).toHaveTextContent("");
    await user.click(button);
    expect(await screen.findByRole("menuitem", { name: /Booking accepted/ })).toBeVisible();
    expect(button).toHaveTextContent("");
    expect(screen.getByRole("menuitem", { name: "Mark all as read" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("is not there for visitors, and asks nothing", async () => {
    const asked = vi.fn();
    server.use(
      http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED")),
      http.get(`${API}/notifications/unread-count`, () => {
        asked();
        return HttpResponse.json({ count: 1 });
      }),
    );
    renderApp();
    const banner = within(screen.getByRole("banner"));
    expect(await banner.findByRole("link", { name: "Log in" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Notifications/ })).not.toBeInTheDocument();
    expect(asked).not.toHaveBeenCalled();
  });

  it("lists the latest 8, with the unread ones marked", async () => {
    const items10 = unread(10).map((n, i) => (i ? n : { ...n, read_at: "2026-12-19T11:00:00Z" }));
    server.use(...serveInbox(items10).handlers);
    const { user } = renderApp();
    await user.click(await bell(/^Notifications, 9/));
    const items = await screen.findAllByRole("menuitem", { name: /News/ });
    expect(items).toHaveLength(8);
    expect(items[0]).not.toHaveTextContent("Unread");
    expect(items[1]).toHaveTextContent("Unread");
    expect(screen.getByRole("menuitem", { name: "See all" })).toHaveAttribute(
      "href",
      "/notifications",
    );
  });

  it("marks the one that is clicked as read, and goes where it leads", async () => {
    const { asked, handlers } = serveInbox([makeNotification({ id: "n1" })]);
    server.use(...handlers);
    const { user, router } = renderApp();
    await user.click(await bell("Notifications, 1 unread"));
    await user.click(await screen.findByRole("menuitem", { name: /Booking accepted/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account/bookings/b1"));
    expect(await bell("Notifications")).toBeInTheDocument();
    expect(asked).toContain("read n1");
  });

  it("doesn't mark a read one again", async () => {
    const { asked, handlers } = serveInbox([makeNotification({ read_at: "2026-12-19T11:00:00Z" })]);
    server.use(...handlers);
    const { user, router } = renderApp();
    await user.click(await bell("Notifications"));
    await user.click(await screen.findByRole("menuitem", { name: /Booking accepted/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account/bookings/b1"));
    expect(asked.filter((what) => what.startsWith("read"))).toEqual([]);
  });

  it.each([null, "https://evil.example/", "//evil.example"])(
    "opens the inbox for one that leads nowhere on this site (%s)",
    async (link) => {
      server.use(...serveInbox([makeNotification({ link })]).handlers);
      const { user } = renderApp();
      await user.click(await bell("Notifications, 1 unread"));
      expect(await screen.findByRole("menuitem", { name: /Booking accepted/ })).toHaveAttribute(
        "href",
        "/notifications",
      );
    },
  );

  it("marks all as read and stays open", async () => {
    server.use(...serveInbox(unread(2)).handlers);
    const { user } = renderApp();
    await user.click(await bell("Notifications, 2 unread"));
    await screen.findAllByRole("menuitem", { name: /News/ });
    await user.click(screen.getByRole("menuitem", { name: "Mark all as read" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Notifications", hidden: true })).toHaveTextContent(
        "",
      ),
    );
    await waitFor(() =>
      expect(within(screen.getByRole("menu")).queryByText("Unread")).not.toBeInTheDocument(),
    );
  });

  it("says when marking all didn't work", async () => {
    server.use(
      http.post(`${API}/notifications/read-all`, () => apiError(500, "INTERNAL_ERROR")),
      ...serveInbox(unread(2)).handlers,
    );
    const { user } = renderApp();
    await user.click(await bell("Notifications, 2 unread"));
    await user.click(await screen.findByRole("menuitem", { name: "Mark all as read" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong on our side");
  });

  it("opens and moves with the keyboard", async () => {
    server.use(...serveInbox(unread(2)).handlers);
    const { user, router } = renderApp();
    (await bell("Notifications, 2 unread")).focus();
    await user.keyboard("{Enter}");
    const items = await screen.findAllByRole("menuitem", { name: /News/ });
    await user.keyboard("{Home}");
    expect(screen.getByRole("menuitem", { name: "Mark all as read" })).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(items[0]).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(items[1]).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(await bell("Notifications, 2 unread")).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    await screen.findAllByRole("menuitem", { name: /News/ });
    await user.keyboard("{Home}{ArrowDown}{Enter}");
    await waitFor(() => expect(router.state.location.pathname).toBe("/account/bookings/b1"));
  });

  it("says when there is nothing yet", async () => {
    const { user } = renderApp();
    await user.click(await bell("Notifications"));
    expect(await screen.findByText("Nothing here yet.")).toBeVisible();
  });

  it("says when the list doesn't load", async () => {
    server.use(http.get(`${API}/notifications`, () => apiError(500, "INTERNAL_ERROR")));
    const { user } = renderApp();
    await user.click(await bell("Notifications"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong on our side");
    expect(screen.getByRole("menuitem", { name: "See all" })).toBeVisible();
  });
});
