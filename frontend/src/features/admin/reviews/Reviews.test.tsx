import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { adminPage, asAdmin, makeAdminReview, serveList } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Reviews for admins", () => {
  beforeEach(() => server.use(...asAdmin));

  it("hides a review and brings it back", async () => {
    let review = makeAdminReview();
    const { handler } = serveList("/admin/reviews", () => adminPage([review]));
    server.use(
      handler,
      http.post(`${API}/admin/reviews/r1/:action`, ({ params }) => {
        review = { ...review, status: params.action === "hide" ? "hidden" : "visible" };
        return HttpResponse.json(review);
      }),
    );
    const { user } = renderApp("/admin/reviews");
    expect(await screen.findByText("The guide was late.")).toBeInTheDocument();
    expect(screen.getByText("2 out of 5 stars")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Hide the review by Mona Hassan" }));
    await user.click(await screen.findByRole("button", { name: "Hide review" }));
    await user.click(
      await screen.findByRole("button", { name: "Restore the review by Mona Hassan" }),
    );
    await user.click(await screen.findByRole("button", { name: "Restore review" }));
    expect(
      await screen.findByRole("button", { name: "Hide the review by Mona Hassan" }),
    ).toBeInTheDocument();
  });

  it("keeps the explanation open when somebody else was faster", async () => {
    const { asked, handler } = serveList("/admin/reviews", () =>
      adminPage(asked.length > 1 ? [] : [makeAdminReview()]),
    );
    server.use(
      handler,
      http.post(`${API}/admin/reviews/r1/hide`, () => apiError(409, "INVALID_STATE_TRANSITION")),
    );
    const { user } = renderApp("/admin/reviews?status=visible");
    await user.click(await screen.findByRole("button", { name: /^Hide the review/ }));
    await user.click(await screen.findByRole("button", { name: "Hide review" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("alert")).toBeInTheDocument();
    expect(asked).toHaveLength(1);
    await user.click(dialog.getByRole("button", { name: "Back" }));
    expect(await screen.findByText("No reviews match")).toBeInTheDocument();
  });

  it("filters by stars, state and tour", async () => {
    const tour = makeAdminReview().tour.id;
    const { asked, handler } = serveList("/admin/reviews", () => adminPage([makeAdminReview()]));
    server.use(handler);
    const { user } = renderApp(`/admin/reviews?tour=${tour}&rating=9`);
    await user.selectOptions(await screen.findByLabelText("Stars"), "1 star");
    await user.click(screen.getByRole("link", { name: "Hidden" }));
    await waitFor(() =>
      expect(asked).toEqual([
        `tour_id=${tour}`,
        `rating=1&tour_id=${tour}`,
        `status=hidden&rating=1&tour_id=${tour}`,
      ]),
    );
  });
});
