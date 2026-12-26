import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { tourFeatures } from "@/test/features";
import { API, apiError } from "@/test/handlers";
import { asProvider, catalog, makeOwnTour, nothingSold, TOUR_ID } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Tour = ReturnType<typeof makeOwnTour>;
const PATH = `/provider/tours/${TOUR_ID}`;
const TOUR_API = `${API}/provider/tours/${TOUR_ID}`;

function serveTour(overrides: Partial<Tour> = {}) {
  const state = { tour: makeOwnTour(overrides), sent: [] as unknown[] };
  server.use(
    http.get(TOUR_API, () => HttpResponse.json(state.tour)),
    http.get(`${TOUR_API}/dates`, () => HttpResponse.json([])),
    http.put(`${TOUR_API}/features`, async ({ request }) => {
      const body = (await request.json()) as { answers: Tour["features"] };
      state.sent.push(body);
      state.tour = { ...state.tour, features: body.answers };
      return HttpResponse.json(state.tour);
    }),
  );
  return state;
}

beforeEach(() => server.use(...asProvider().handlers, ...catalog, ...nothingSold, tourFeatures));

const section = async () => within(await screen.findByRole("region", { name: "Features" }));
const choice = async (feature: string, answer: string) => {
  const group = await (await section()).findByRole("radiogroup", { name: feature });
  return within(group).getByRole("radio", { name: answer });
};

describe("Features of a tour", () => {
  it("shows the answers in four named groups, and saves only what is answered", async () => {
    const state = serveTour({ status: "published", features: { pets_allowed: false } });
    const { user } = renderApp(PATH);
    const save = await (await section()).findByRole("button", { name: "Save features" });
    expect(await choice("Pets allowed", "No")).toBeChecked();
    expect(await choice("Hotel pickup", "Not answered")).toBeChecked();
    for (const name of ["Transport", "Who it suits", "Group and guide"])
      expect((await section()).getByRole("group", { name })).toBeInTheDocument();
    expect(save).toBeDisabled();

    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click(await choice("Pets allowed", "Not answered"));
    expect(await screen.findByText("Not saved yet.")).toBeInTheDocument();
    await user.click(save);
    expect(await screen.findByText("Your answers are saved.")).toBeInTheDocument();
    expect(state.sent).toEqual([{ answers: { hotel_pickup: true } }]);
    expect(await choice("Hotel pickup", "Yes")).toBeChecked();
    expect(save).toBeDisabled();
  });

  it("works with the keyboard", async () => {
    serveTour({ status: "published" });
    const { user } = renderApp(PATH);
    (await choice("Hotel pickup", "Not answered")).focus();
    await user.keyboard("{ArrowLeft}");
    expect(await choice("Hotel pickup", "No")).toBeChecked();
    await user.tab();
    expect(await choice("Airport pickup", "Not answered")).toHaveFocus();
  });

  it("keeps the choices when saving fails", async () => {
    serveTour({ status: "published" });
    server.use(http.put(`${TOUR_API}/features`, () => HttpResponse.error()));
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    expect(await (await section()).findByRole("alert")).toHaveTextContent(
      "We couldn't reach the server",
    );
    expect(await choice("Hotel pickup", "Yes")).toBeChecked();
    expect((await section()).getByRole("button", { name: "Save features" })).toBeEnabled();
  });

  it("keeps an answer that another tab has saved, or that the list here doesn't know", async () => {
    const state = serveTour({ status: "published", features: { brand_new: true } });
    const { user, queryClient } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    state.tour = { ...state.tour, features: { brand_new: true, private_tour: false } };
    await queryClient.invalidateQueries({ queryKey: ["provider"] });
    await waitFor(async () => expect(await choice("Private tour", "No")).toBeChecked());
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    await screen.findByText("Your answers are saved.");
    expect(state.sent).toEqual([
      { answers: { brand_new: true, private_tour: false, hotel_pickup: true } },
    ]);
  });

  it.each(["published", "draft"] as const)(
    "asks before unsaved answers of a %s tour are lost",
    async (status) => {
      serveTour({ status });
      const { user } = renderApp(PATH);
      await user.click(await choice("Hotel pickup", "Yes"));
      await user.click(screen.getAllByRole("link", { name: "Bookings" })[0] as HTMLElement);
      expect(await screen.findByRole("dialog")).toHaveTextContent("Leave without saving?");
    },
  );

  it("sends a draft for review only once its answers are saved", async () => {
    serveTour();
    const { user } = renderApp(PATH);
    const panel = within(await screen.findByRole("complementary", { name: "Send for review" }));
    const send = panel.getByRole("button", { name: "Send for review" });
    expect(send).toBeEnabled();
    await user.click(await choice("Hotel pickup", "Yes"));
    expect(send).toBeDisabled();
    expect(panel.getByText("Save your answers about features first.")).toBeInTheDocument();
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    await waitFor(() => expect(send).toBeEnabled());
  });

  it("shows the answers without a form while our team checks the tour", async () => {
    serveTour({
      status: "pending_review",
      features: { hotel_pickup: true, private_tour: true, pets_allowed: false },
    });
    renderApp(PATH);
    const shown = await section();
    await waitFor(() =>
      expect(shown.getByText("Yes").nextElementSibling).toHaveTextContent(
        "Hotel pickup, Private tour",
      ),
    );
    expect(shown.getByText("No").nextElementSibling).toHaveTextContent("Pets allowed");
    expect(shown.queryByRole("radio")).not.toBeInTheDocument();
  });

  it.each(["published", "pending_review"] as const)(
    "opens a %s tour of an API that is older than the website",
    async (status) => {
      serveTour({ status, features: undefined as unknown as Tour["features"] });
      renderApp(PATH);
      expect(await (await section()).findByText(/Travelers can|No feature/)).toBeInTheDocument();
    },
  );

  it("offers to load the list again", async () => {
    serveTour({ status: "published" });
    server.use(http.get(`${API}/tour-features`, () => apiError(422, "VALIDATION_ERROR")));
    const { user } = renderApp(PATH);
    const again = await (await section()).findByRole("button", { name: "Try again" });
    server.use(tourFeatures);
    await user.click(again);
    expect(await choice("Hotel pickup", "Not answered")).toBeInTheDocument();
  });
});
