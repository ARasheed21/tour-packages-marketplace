import { screen, within } from "@testing-library/react";
import { http } from "msw";

import { adminPage, asAdmin, makeAdminProvider, makeAdminTour, serveList } from "@/test/admin";
import { API, apiError, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

function serveNumbers(waiting: boolean) {
  server.use(
    serveList("/admin/providers", (q) =>
      q.get("approval_status") === "pending" && waiting
        ? adminPage([makeAdminProvider()], 7)
        : adminPage([]),
    ).handler,
    serveList("/admin/tours", (q) =>
      q.get("status") === "pending_review"
        ? adminPage(waiting ? [makeAdminTour()] : [])
        : adminPage([makeAdminTour({ status: "published" })], 1234),
    ).handler,
    serveList("/admin/bookings", () => adminPage([], 3)).handler,
    serveList("/admin/payments", () => adminPage([], 2)).handler,
    serveList("/admin/payouts", () => adminPage([], 5)).handler,
    serveList("/admin/users", () => adminPage([], 42)).handler,
  );
}

describe("Admin dashboard", () => {
  beforeEach(() => server.use(...asAdmin));

  it("shows what waits for a decision, and the totals", async () => {
    serveNumbers(true);
    renderApp("/admin");
    expect(
      await screen.findByRole("region", { name: "Providers waiting for approval (7)" }),
    ).toHaveTextContent("Nile Trips");
    expect(screen.getByRole("region", { name: "Tours to review (1)" })).toHaveTextContent(
      "Valley of the Kings",
    );
    expect(screen.getByRole("link", { name: "See all 7 providers" })).toHaveAttribute(
      "href",
      "/admin/providers?status=pending",
    );
    expect(await screen.findByRole("link", { name: "1,234 live tours" })).toHaveAttribute(
      "href",
      "/admin/tours?status=published",
    );
    const decisions = within(screen.getByRole("list", { name: "Waiting for a decision" }));
    const tiles = [
      ["Tours to review 1 Sent by providers", "/admin/tours?status=pending_review"],
      ["New providers 7 Waiting for approval", "/admin/providers?status=pending"],
      ["Payments to check 2 Need attention", "/admin/payments?show=attention"],
      ["Payouts to check 5 Need attention", "/admin/payouts?show=attention"],
    ] as const;
    for (const [name, href] of tiles)
      expect(await decisions.findByRole("link", { name })).toHaveAttribute("href", href);
  });

  it("says when nothing waits", async () => {
    serveNumbers(false);
    renderApp("/admin");
    expect(await screen.findByText("Nothing is waiting for you.")).toBeInTheDocument();
  });

  it("offers another try when it doesn't load", async () => {
    serveNumbers(true);
    server.use(http.get(`${API}/admin/tours`, () => apiError(500, "INTERNAL_ERROR")));
    renderApp("/admin");
    expect(await screen.findByText("The dashboard didn't load")).toBeInTheDocument();
  });
});

it("keeps other people out of every admin page", async () => {
  server.use(...signedInAs(makeUser({ role: "traveler" })));
  const { router } = renderApp("/admin/users");
  expect(
    await screen.findByRole("heading", { name: "Not available for your account" }),
  ).toBeInTheDocument();
  expect(router.state.location.pathname).toBe("/forbidden");
});
