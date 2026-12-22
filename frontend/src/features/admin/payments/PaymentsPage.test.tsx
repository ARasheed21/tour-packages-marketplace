import { screen, waitFor } from "@testing-library/react";

import { adminPage, asAdmin, serveList } from "@/test/admin";
import { OWN_BOOKING_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { AdminPaymentRow } from "../api";

function row(overrides: Partial<AdminPaymentRow> = {}): AdminPaymentRow {
  return {
    id: crypto.randomUUID(),
    reference_type: "booking",
    reference_id: OWN_BOOKING_ID,
    name: "Mona Hassan, Valley of the Kings",
    state: "paid",
    mode: "live",
    amount: "6305.50",
    currency: "EGP",
    created_at: "2026-12-22T10:00:00Z",
    paid_at: "2026-12-22T10:05:00Z",
    needs_attention: null,
    refunded: "0.00",
    refunding: "0.00",
    ...overrides,
  };
}

describe("Payments for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  it("lists them with what went back, and leads to the booking", async () => {
    const rows = [
      row({ name: "A", needs_attention: "refund_failed", refunding: "100.00" }),
      row({ name: "B", refunding: "100.00", refunded: "50.00", mode: "test" }),
      row({ name: "C", refunded: "6305.50" }),
      row({ name: "D" }),
      row({ name: "E", state: "unpaid", paid_at: null }),
    ];
    server.use(serveList("/admin/payments", () => adminPage(rows)).handler);
    renderApp("/admin/payments");
    const cards = await screen.findAllByRole("article");
    const texts = [
      "Needs attention",
      /test, no real money.*EGP\s50 went back, EGP\s100 still has to go back.*Refund on its way/,
      /EGP\s6,305\.50 went back.*Refunded/,
      /Paid$/,
      /Started .*Not paid yet/,
    ];
    texts.forEach((text, index) => expect(cards[index]).toHaveTextContent(text));
    expect(screen.getByRole("link", { name: "D" })).toHaveAttribute(
      "href",
      `/admin/bookings/${OWN_BOOKING_ID}`,
    );
  });

  it("narrows them down", async () => {
    const { asked, handler } = serveList("/admin/payments", () => adminPage([]));
    server.use(handler);
    const { user } = renderApp("/admin/payments");
    expect(await screen.findByText("No payments yet")).toBeInTheDocument();
    for (const [name, query] of [
      ["Paid", "state=paid"],
      ["Needs attention", "needs_attention=true"],
      ["Refund on its way", "refund=on_its_way"],
      ["Refunded", "refund=done"],
    ] as const) {
      await user.click(screen.getByRole("link", { name }));
      await waitFor(() => expect(asked.at(-1)).toBe(query));
    }
    expect(await screen.findByText("No payments match")).toBeInTheDocument();
  });
});
