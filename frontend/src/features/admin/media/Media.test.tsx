import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import { adminPage, asAdmin, PROVIDER_ID, serveList } from "@/test/admin";
import { API } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type AdminMedia = components["schemas"]["AdminMediaOut"];
const MB = 1024 * 1024;

function makeItem(overrides: Partial<AdminMedia> = {}): AdminMedia {
  return {
    id: "01a29000-0000-7000-8000-0000000000a1",
    owner_id: PROVIDER_ID,
    purpose: "tour_photo",
    visibility: "public",
    status: "ready",
    content_type: "image/webp",
    size_bytes: 300_000,
    width: 2048,
    height: 1365,
    attached_type: "tour",
    attached_id: "01a29000-0000-7000-8000-0000000000b1",
    error_code: null,
    preview_url: "https://photos.test/thumb.webp",
    created_at: "2026-12-20T10:00:00Z",
    ...overrides,
  };
}

const usage = {
  used_bytes: 1024 * MB,
  budget_bytes: 5 * 1024 * MB,
  used_percent: 20,
  purposes: [{ purpose: "tour_photo", count: 120, bytes: 1024 * MB, failed: 2, without_sizes: 5 }],
};

describe("Media for admins", () => {
  beforeEach(() =>
    server.use(
      ...asAdmin,
      http.get(`${API}/admin/media/usage`, () => HttpResponse.json(usage)),
    ),
  );

  it("shows the storage used and every upload", async () => {
    const failed = makeItem({
      id: "01a29000-0000-7000-8000-0000000000a2",
      status: "failed",
      error_code: "too_many_pixels",
      attached_type: null,
      attached_id: null,
      preview_url: null,
    });
    server.use(serveList("/admin/media", () => adminPage([makeItem(), failed])).handler);
    renderApp("/admin/media");
    expect(await screen.findByText(/1 GB of 5 GB free storage used \(20%\)/)).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "Storage used" })).toHaveAttribute(
      "aria-valuenow",
      "20",
    );
    expect(screen.getByText("120 · 1 GB")).toBeInTheDocument();
    expect(screen.getByText(/2 uploads failed/)).toBeInTheDocument();
    expect(screen.getByText(/5 old photos are still waiting/)).toBeInTheDocument();
    expect(await screen.findByText("2 uploads")).toBeInTheDocument();
    expect(screen.getByText("Too many pixels")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "a tour" })).toHaveAttribute(
      "href",
      "/admin/tours/01a29000-0000-7000-8000-0000000000b1",
    );
  });

  it("removes an upload with a reason", async () => {
    let items = [makeItem()];
    server.use(serveList("/admin/media", () => adminPage(items)).handler);
    let sent: unknown = null;
    server.use(
      http.delete(`${API}/admin/media/:id`, async ({ request }) => {
        sent = await request.json();
        items = [];
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user } = renderApp("/admin/media");
    await user.click(await screen.findByRole("button", { name: /^Remove the tour photo/ }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Remove upload" }));
    expect(await dialog.findByText("Choose a reason.")).toBeInTheDocument();
    await user.selectOptions(dialog.getByLabelText("Reason"), "copyright");
    await user.click(dialog.getByRole("button", { name: "Remove upload" }));
    expect(await screen.findByText("No uploads yet")).toBeInTheDocument();
    expect(sent).toEqual({ reason_code: "copyright" });
  });

  it("filters by kind, use and state", async () => {
    const { asked, handler } = serveList("/admin/media", () => adminPage([]));
    server.use(handler);
    const { user } = renderApp("/admin/media?status=failed");
    await user.selectOptions(await screen.findByLabelText("In use"), "Not in use");
    await user.selectOptions(screen.getByLabelText("Kind"), "Tour photos");
    expect(await screen.findByText("No uploads match")).toBeInTheDocument();
    expect(asked.at(-1)).toBe("status=failed&purpose=tour_photo&attached=false");
  });
});
