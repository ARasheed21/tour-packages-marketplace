import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { FEATURES, tourFeatures } from "@/test/features";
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
    http.patch(`${TOUR_API}/features`, async ({ request }) => {
      const body = (await request.json()) as { answers: Record<string, boolean | null> };
      state.sent.push(body);
      const features = Object.entries({ ...state.tour.features, ...body.answers });
      state.tour = {
        ...state.tour,
        features: Object.fromEntries(features.filter(([, answer]) => answer !== null)),
      } as Tour;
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
  it("shows the answers in four named groups, and sends only what changed", async () => {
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
    expect(state.sent).toEqual([{ answers: { hotel_pickup: true, pets_allowed: null } }]);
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
    server.use(http.patch(`${TOUR_API}/features`, () => HttpResponse.error()));
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    expect(await (await section()).findByRole("alert")).toHaveTextContent(
      "We couldn't reach the server",
    );
    expect(await choice("Hotel pickup", "Yes")).toBeChecked();
    expect((await section()).getByRole("button", { name: "Save features" })).toBeEnabled();
  });

  it("doesn't undo an answer that another tab has saved", async () => {
    const state = serveTour({ status: "published" });
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click(await choice("Pets allowed", "No"));
    await user.click(await choice("Pets allowed", "Not answered"));
    // This page doesn't know about it when it saves.
    state.tour = { ...state.tour, features: { private_tour: false, pets_allowed: true } };
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    await screen.findByText("Your answers are saved.");
    expect(state.sent).toEqual([{ answers: { hotel_pickup: true } }]);
    expect(await choice("Private tour", "No")).toBeChecked();
    expect(await choice("Pets allowed", "Yes")).toBeChecked();
  });

  it("forgets a choice that was taken back", async () => {
    const state = serveTour({ status: "published" });
    const { user, queryClient } = renderApp(PATH);
    await user.click(await choice("Pets allowed", "No"));
    await user.click(await choice("Pets allowed", "Not answered"));
    state.tour = { ...state.tour, features: { pets_allowed: true } };
    await queryClient.invalidateQueries({ queryKey: ["provider"] });
    await waitFor(async () => expect(await choice("Pets allowed", "Yes")).toBeChecked());
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    await screen.findByText("Your answers are saved.");
    expect(state.sent).toEqual([{ answers: { hotel_pickup: true } }]);
  });

  it("takes no other choice while it saves", async () => {
    serveTour({ status: "published" });
    let answer = () => {};
    server.use(
      http.patch(`${TOUR_API}/features`, async () => {
        await new Promise<void>((resolve) => (answer = resolve));
        return HttpResponse.json(makeOwnTour({ status: "published" }));
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    expect(await choice("Private tour", "Yes")).toBeDisabled();
    answer();
    await waitFor(async () => expect(await choice("Private tour", "Yes")).toBeEnabled());
  });

  it("keeps unsaved answers when the tour is taken offline", async () => {
    const state = serveTour({ status: "published" });
    server.use(
      http.post(`${TOUR_API}/unpublish`, () => {
        state.tour = { ...state.tour, status: "draft" };
        return HttpResponse.json(state.tour);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click(screen.getByRole("button", { name: "Take offline" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Take offline" }));
    await screen.findByRole("complementary", { name: "Send for review" });
    expect(await choice("Hotel pickup", "Yes")).toBeChecked();
    expect((await section()).getByText("Not saved yet.")).toBeInTheDocument();
  });

  it("says which answers weren't saved when the tour is locked meanwhile", async () => {
    const state = serveTour();
    server.use(
      http.patch(`${TOUR_API}/features`, () => {
        state.tour = { ...state.tour, status: "pending_review" };
        return apiError(409, "TOUR_NOT_EDITABLE");
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click(await choice("Pets allowed", "No"));
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    const lost = await screen.findByText("These answers are not saved");
    const alert = lost.closest("[role=alert]") as HTMLElement;
    expect(alert).toHaveTextContent("Hotel pickup: Yes");
    expect(alert).toHaveTextContent("Pets allowed: No");
    expect((await section()).queryByRole("radio")).not.toBeInTheDocument();
    await user.click(within(alert).getByRole("button", { name: "Discard these answers" }));
    expect(screen.queryByText("These answers are not saved")).not.toBeInTheDocument();
    await user.click(screen.getAllByRole("link", { name: "Bookings" })[0] as HTMLElement);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("drops an answer about a feature that is gone, and can save the rest", async () => {
    const state = serveTour({ status: "published" });
    const { user } = renderApp(PATH);
    await user.click(await choice("Hotel pickup", "Yes"));
    await user.click(await choice("Pets allowed", "No"));
    server.use(
      http.get(`${API}/tour-features`, () =>
        HttpResponse.json(FEATURES.filter(({ key }) => key !== "pets_allowed")),
      ),
      http.patch(`${TOUR_API}/features`, () => apiError(422, "VALIDATION_ERROR"), { once: true }),
    );
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    expect(await (await section()).findByRole("alert")).toHaveTextContent(
      "The list of features has changed",
    );
    expect((await section()).queryByText("Pets allowed")).not.toBeInTheDocument();
    await user.click((await section()).getByRole("button", { name: "Save features" }));
    await screen.findByText("Your answers are saved.");
    expect(state.sent).toEqual([{ answers: { hotel_pickup: true } }]);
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
