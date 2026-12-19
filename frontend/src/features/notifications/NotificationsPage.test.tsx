import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import {
  API,
  apiError,
  makeNotification,
  makeUser,
  page,
  serveInbox,
  signedInAs,
} from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const READ = "2026-12-19T11:00:00Z";
const ACCEPTED = makeNotification({ id: "n1" });
const NEWS = makeNotification({
  id: "n2",
  type: "announcement",
  category: "announcements",
  title: "Holiday hours",
  body: "We answer more slowly\nuntil January 2.",
  link: null,
});
const OLD = makeNotification({ id: "n3", title: "Booking request closed", read_at: READ });

const main = () => within(screen.getByRole("main"));

describe("Notifications page", () => {
  beforeEach(() => server.use(...signedInAs(makeUser())));

  it("lists all of them, or only the unread ones", async () => {
    const { asked, handlers } = serveInbox([ACCEPTED, NEWS, OLD]);
    server.use(...handlers);
    const { user, router } = renderApp("/notifications");
    expect(await screen.findByRole("heading", { name: /Booking accepted/ })).toBeInTheDocument();
    expect(main().getAllByRole("article")).toHaveLength(3);
    expect(main().getByRole("link", { name: "All" })).toHaveAttribute("aria-current", "page");
    expect(main().getByText(/We answer more slowly/)).toHaveTextContent("until January 2.");

    await user.click(main().getByRole("link", { name: "Unread" }));
    await waitFor(() => expect(main().getAllByRole("article")).toHaveLength(2));
    expect(router.state.location.search).toBe("?show=unread");
    expect(asked).toEqual(["list false -", "list true -"]);
  });

  it("loads more", async () => {
    server.use(
      http.get(`${API}/notifications`, ({ request }) =>
        HttpResponse.json(
          new URL(request.url).searchParams.get("cursor") === "next"
            ? page([OLD])
            : page([ACCEPTED], "next"),
        ),
      ),
    );
    const { user } = renderApp("/notifications");
    await user.click(await screen.findByRole("button", { name: "Load more notifications" }));
    expect(
      await screen.findByRole("heading", { name: "Booking request closed" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Load more/ })).not.toBeInTheDocument();
  });

  it("opens what one is about, and marks it as read", async () => {
    const { asked, handlers } = serveInbox([ACCEPTED]);
    server.use(...handlers);
    const { user, router } = renderApp("/notifications");
    await user.click(await screen.findByRole("link", { name: "Booking accepted" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account/bookings/b1"));
    await waitFor(() => expect(asked).toContain("read n1"));
  });

  it("marks one that leads nowhere as read, and keeps the keyboard", async () => {
    const { asked, handlers } = serveInbox([NEWS]);
    server.use(...handlers);
    const { user } = renderApp("/notifications");
    expect(await screen.findByText("1 unread")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Holiday hours" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark as read: Holiday hours" }));
    expect(await screen.findByText("Everything is read")).toHaveFocus();
    expect(asked).toContain("read n2");
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /^Mark as read/ })).not.toBeInTheDocument(),
    );
  });

  it("marks all as read", async () => {
    server.use(...serveInbox([ACCEPTED, NEWS]).handlers);
    const { user } = renderApp("/notifications");
    expect(await screen.findByText("2 unread")).toBeInTheDocument();
    await user.click(main().getByRole("button", { name: "Mark all as read" }));
    expect(await screen.findByText("Everything is read")).toHaveFocus();
    expect(main().queryByRole("button", { name: "Mark all as read" })).not.toBeInTheDocument();
  });

  it("says when marking didn't work", async () => {
    server.use(
      http.post(`${API}/notifications/read-all`, () => apiError(500, "INTERNAL_ERROR")),
      ...serveInbox([ACCEPTED]).handlers,
    );
    const { user } = renderApp("/notifications");
    await screen.findByText("1 unread");
    await user.click(main().getByRole("button", { name: "Mark all as read" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong on our side");
  });

  it("says when there is nothing", async () => {
    server.use(...serveInbox([OLD]).handlers);
    const { user } = renderApp("/notifications?show=unread");
    expect(await screen.findByRole("heading", { name: "Nothing unread" })).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Show all notifications" }));
    expect(
      await screen.findByRole("heading", { name: "Booking request closed" }),
    ).toBeInTheDocument();

    server.use(...serveInbox([]).handlers);
    renderApp("/notifications");
    expect(
      await screen.findByRole("heading", { name: "No notifications yet" }),
    ).toBeInTheDocument();
  });

  it.each(["traveler", "provider", "admin"] as const)("is in the menu of a %s", async (role) => {
    server.use(...signedInAs(makeUser({ role })));
    const { user } = renderApp();
    await user.click(await screen.findByRole("button", { name: /^Account menu/ }));
    expect(await screen.findByRole("menuitem", { name: "Notifications" })).toHaveAttribute(
      "href",
      "/notifications",
    );
  });

  it.each(["/notifications", "/notifications/settings"])("asks to log in (%s)", async (path) => {
    server.use(http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED")));
    const { router } = renderApp(path);
    await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
    expect(router.state.location.search).toBe(`?next=${encodeURIComponent(path)}`);
  });
});
