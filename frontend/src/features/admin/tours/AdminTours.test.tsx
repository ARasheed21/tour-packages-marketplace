import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import {
  adminPage,
  asAdmin,
  makeAdminProvider,
  makeAdminTour,
  PROVIDER_ID,
  serveList,
} from "@/test/admin";
import { tourFeatures } from "@/test/features";
import { API, apiError } from "@/test/handlers";
import { TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Tour = ReturnType<typeof makeAdminTour>;
const PATH = `/admin/tours/${TOUR_ID}`;
const TOUR_API = `${API}/admin/tours/${TOUR_ID}`;

/** The tour page, and what each action makes of the tour. */
function serveTour(overrides: Partial<Tour>, results: Record<string, Partial<Tour>> = {}) {
  const state = { tour: makeAdminTour(overrides) };
  const sent: [string, unknown][] = [];
  server.use(
    http.get(TOUR_API, () => HttpResponse.json(state.tour)),
    http.post(`${TOUR_API}/:action`, async ({ params, request }) => {
      const action = String(params.action);
      const text = await request.text();
      sent.push([action, text ? JSON.parse(text) : null]);
      state.tour = { ...state.tour, ...results[action] };
      return HttpResponse.json(state.tour);
    }),
  );
  return { state, sent };
}

describe("Tours for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  it("lists the tours of one provider, and the way back to all", async () => {
    const { asked, handler } = serveList("/admin/tours", () => adminPage([makeAdminTour()]));
    server.use(
      handler,
      http.get(`${API}/admin/providers/${PROVIDER_ID}`, () =>
        HttpResponse.json(makeAdminProvider()),
      ),
    );
    const { user } = renderApp(`/admin/tours?provider=${PROVIDER_ID}&status=nonsense`);
    expect(await screen.findByText("Tours of Nile Trips")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "To review" }));
    await user.click(screen.getByRole("link", { name: "Show all" }));
    await waitFor(() =>
      expect(asked).toEqual([
        `provider_id=${PROVIDER_ID}`,
        `status=pending_review&provider_id=${PROVIDER_ID}`,
        "status=pending_review",
      ]),
    );
  });

  it("shows what the provider answered about features", async () => {
    serveTour({ features: { hotel_pickup: true, pets_allowed: false } });
    server.use(tourFeatures);
    renderApp(PATH);
    const section = within(await screen.findByRole("region", { name: "Features" }));
    expect((await section.findByText("Yes")).nextElementSibling).toHaveTextContent("Hotel pickup");
    expect(section.getByText("No").nextElementSibling).toHaveTextContent("Pets allowed");
  });

  it("approves the version that is on the screen", async () => {
    const { sent } = serveTour({}, { approve: { status: "published" } });
    const { user } = renderApp(PATH);
    expect(await screen.findByText("We leave early.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve" }));
    await user.click(await screen.findByRole("button", { name: "Approve tour" }));
    expect(await screen.findByText(/Travelers can find and book/)).toBeInTheDocument();
    expect(sent).toEqual([["approve", { submitted_at: "2026-12-12T10:00:00Z" }]]);
  });

  it("asks to read a version that came in meanwhile, and only then offers to approve it", async () => {
    const { state } = serveTour({});
    server.use(http.post(`${TOUR_API}/approve`, () => apiError(409, "TOUR_CHANGED")));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Approve" }));
    state.tour = {
      ...state.tour,
      submitted_at: "2026-12-13T09:00:00Z",
      description: "We leave late.",
    };
    await user.click(await screen.findByRole("button", { name: "Approve tour" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("alert")).toHaveTextContent("has sent a new version");
    await user.click(dialog.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("We leave late.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "I have read the new version" }));
    expect(screen.getByRole("button", { name: "Approve" })).toBeInTheDocument();
  });

  it("sends the tour back with what to change", async () => {
    const reason = "Say what lunch is.";
    const { sent } = serveTour({}, { reject: { status: "rejected", rejection_reason: reason } });
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Ask for changes" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Send back" }));
    expect(await dialog.findByText("Write what has to change.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("What has to change"), reason);
    await user.click(dialog.getByRole("button", { name: "Send back" }));
    expect(await screen.findByText(reason)).toBeInTheDocument();
    expect(sent).toEqual([["reject", { reason }]]);
  });

  it("leads to the provider when they have to be approved first", async () => {
    serveTour({
      provider: { id: PROVIDER_ID, business_name: "Nile Trips", approval_status: "suspended" },
    });
    renderApp(PATH);
    expect(await screen.findByText(/Nile Trips isn't approved/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask for changes" })).toBeInTheDocument();
  });

  it("features, hides and restores a live tour", async () => {
    const { sent } = serveTour(
      { status: "published" },
      {
        feature: { is_featured: true },
        hide: { status: "hidden", is_featured: false },
        restore: { status: "unpublished" },
      },
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByRole("link", { name: "Open the public page" })).toHaveAttribute(
      "href",
      `/tours/${TOUR_ID}/valley-of-the-kings`,
    );
    await user.click(screen.getByRole("button", { name: "Feature" }));
    await user.click(await screen.findByRole("button", { name: "Feature tour" }));
    expect(await screen.findByText("Featured")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop featuring" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hide" }));
    await user.click(await screen.findByRole("button", { name: "Hide tour" }));
    await user.click(await screen.findByRole("button", { name: "Restore" }));
    await user.click(await screen.findByRole("button", { name: "Restore tour" }));
    expect(await screen.findByText("Offline")).toBeInTheDocument();
    expect(sent.map(([action]) => action)).toEqual(["feature", "hide", "restore"]);
  });

  it("offers nothing for an archived tour", async () => {
    serveTour({ status: "archived" });
    renderApp(PATH);
    expect(await screen.findByText("This tour is closed for good.")).toBeInTheDocument();
    for (const name of ["Archive", "Hide", "Feature", "Approve"])
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });
});
