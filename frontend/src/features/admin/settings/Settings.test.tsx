import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { Settings } from "../api";
import { asAdmin } from "@/test/admin";
import { API } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const SETTINGS: Settings = {
  cancellation_cutoff_hours: 24,
  pending_booking_expiry_hours: 48,
  max_open_requests_per_traveler: 10,
  auto_complete_after_days: 3,
  max_images_per_tour: 10,
  show_provider_contact_to_travelers: false,
};

describe("Platform settings", () => {
  beforeEach(() => server.use(...asAdmin));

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
    await user.click(save);
    const done = await screen.findByText("The settings are saved.");
    // The button is off again, and a switched off button can't keep the keyboard.
    expect(done.closest("[tabindex]")).toHaveFocus();
    expect(sent).toEqual([{ max_images_per_tour: 12, show_provider_contact_to_travelers: true }]);
    expect(save).toBeDisabled();
  });
});
