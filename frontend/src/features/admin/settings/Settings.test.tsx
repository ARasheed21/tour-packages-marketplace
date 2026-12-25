import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { Settings } from "../api";
import { formatDate } from "@/lib/format";
import { asAdmin } from "@/test/admin";
import { API } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const SETTINGS: Settings = {
  pending_booking_expiry_hours: 48,
  max_open_requests_per_traveler: 10,
  auto_complete_after_days: 3,
  payment_window_hours: 24,
  commission_percent: 10,
  payout_wait_days: 14,
  max_images_per_tour: 10,
  show_provider_contact_to_travelers: false,
  price_suggestions: true,
};

describe("Platform settings", () => {
  beforeEach(() => server.use(...asAdmin));

  it("asks an admin about an exchange rate that jumped", async () => {
    const rate = { id: "r1", base: "USD", quote: "EGP", day: "2026-12-18", rate: "48.50000000" };
    const held = { ...rate, id: "r2", day: "2026-12-22", rate: "70.00000000" };
    server.use(
      http.get(`${API}/admin/settings`, () => HttpResponse.json(SETTINGS)),
      http.get(`${API}/admin/exchange-rates`, () =>
        HttpResponse.json({ current: rate, usable: false, held }),
      ),
      http.post(`${API}/admin/exchange-rates/r2/confirm`, () =>
        HttpResponse.json({ current: held, usable: true, held: null }),
      ),
    );
    const { user } = renderApp("/admin/settings");
    expect(
      await screen.findByText(`1 USD = 48.5 EGP, from ${formatDate("2026-12-18")}`),
    ).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("nobody can start a payment");
    await user.click(screen.getByRole("button", { name: "Use this rate" }));
    expect(
      await screen.findByText(`1 USD = 70 EGP, from ${formatDate("2026-12-22")}`),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use this rate" })).not.toBeInTheDocument();
  });

  it("saves only the settings that changed", async () => {
    const sent: unknown[] = [];
    server.use(
      http.get(`${API}/admin/settings`, () => HttpResponse.json(SETTINGS)),
      http.patch(`${API}/admin/settings`, async ({ request }) => {
        const body = (await request.json()) as Partial<Settings>;
        sent.push(body);
        return HttpResponse.json({ ...SETTINGS, ...body });
      }),
    );
    const { user } = renderApp("/admin/settings");
    const photos = await screen.findByLabelText("Photos per tour");
    const save = screen.getByRole("button", { name: "Save changes" });
    expect(save).toBeDisabled();

    await user.clear(photos);
    await user.click(save);
    expect(await screen.findByText("Enter a whole number from 1 to 30.")).toBeInTheDocument();
    await user.type(photos, "12");
    await user.click(screen.getByLabelText(/Show travelers how to contact/));
    await user.click(screen.getByLabelText(/Suggest prices to providers/));
    await user.click(save);
    const done = await screen.findByText("The settings are saved.");
    // The button is off again, and a switched off button can't keep the keyboard.
    expect(done.closest("[tabindex]")).toHaveFocus();
    expect(sent).toEqual([
      {
        max_images_per_tour: 12,
        show_provider_contact_to_travelers: true,
        price_suggestions: false,
      },
    ]);
    expect(save).toBeDisabled();
  });
});
