import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, page } from "@/test/handlers";
import { asProvider, makeOwnTour, makeProviderBooking, nothingSold } from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("Provider dashboard", () => {
  it("shows what needs an answer first, the most urgent on top", async () => {
    server.use(
      ...asProvider().handlers,
      http.get(`${API}/provider/tours`, ({ request }) => {
        const rejected = new URL(request.url).searchParams.get("status") === "rejected";
        return HttpResponse.json(
          page([
            rejected
              ? makeOwnTour({ status: "rejected", title: "Blurry tour" })
              : makeOwnTour({ status: "published" }),
          ]),
        );
      }),
      http.get(`${API}/provider/bookings`, ({ request }) => {
        const query = new URL(request.url).searchParams;
        if (query.get("status") === "pending") {
          return HttpResponse.json(
            page([
              makeProviderBooking({ id: "1", contact_name: "Later" }),
              makeProviderBooking({
                id: "2",
                contact_name: "Sooner",
                answer_due_at: "2099-01-01T10:00:00Z",
              }),
            ]),
          );
        }
        return HttpResponse.json(
          page([
            query.has("date_to")
              ? makeProviderBooking({ id: "3", status: "accepted", date: "2020-01-01" })
              : makeProviderBooking({ id: "4", status: "accepted" }),
          ]),
        );
      }),
    );
    renderApp("/provider");

    const requests = await screen.findByRole("region", { name: "Waiting for your answer" });
    const rows = within(requests).getAllByRole("article");
    expect(rows[0]).toHaveTextContent("Sooner");
    expect(rows[1]).toHaveTextContent("Later");
    expect(rows[0]).toHaveTextContent(/Answer by/);
    expect(screen.getByRole("region", { name: "Trips to mark as completed" })).toHaveTextContent(
      "Mark as completed",
    );
    expect(screen.getByRole("region", { name: "Tours that need changes" })).toHaveTextContent(
      "Blurry tour",
    );
    expect(screen.getByRole("region", { name: "Next trips" })).toBeInTheDocument();
    expect(screen.queryByText(/Nothing needs your answer/)).not.toBeInTheDocument();
  });

  it("invites an approved provider without tours to create one", async () => {
    server.use(...asProvider().handlers, ...nothingSold);
    renderApp("/provider");
    expect(
      await screen.findByRole("heading", { name: "Create your first tour" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "New tour" })).toHaveAttribute(
      "href",
      "/provider/tours/new",
    );
  });

  it("offers another try when it doesn't load", async () => {
    let works = false;
    server.use(
      ...asProvider().handlers,
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([]))),
      http.get(`${API}/provider/bookings`, () =>
        works ? HttpResponse.json(page([])) : apiError(403, "FORBIDDEN"),
      ),
    );
    const { user } = renderApp("/provider");
    expect(await screen.findByText("Your dashboard didn't load")).toBeInTheDocument();
    works = true;
    await user.click(screen.getByRole("button", { name: /Try again/ }));
    expect(
      await screen.findByRole("heading", { name: "Create your first tour" }),
    ).toBeInTheDocument();
  });
});

describe("Approval", () => {
  it("keeps the tour tools closed until the business is approved", async () => {
    server.use(...asProvider({ approval_status: "pending" }).handlers);
    const { user } = renderApp("/provider/tours");
    expect(await screen.findByRole("heading", { name: "Not open yet" })).toBeInTheDocument();
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    await user.click(screen.getByRole("link", { name: "Open business profile" }));
    expect(await screen.findByLabelText("Business name")).toHaveValue("Nile Trips");
  });

  it("shows why a business was rejected, and sends it again", async () => {
    const { state, handlers } = asProvider({
      approval_status: "rejected",
      rejection_reason: "Please add your licence number.",
    });
    server.use(
      ...handlers,
      http.post(`${API}/provider/profile/resubmit`, () => {
        state.profile = { ...state.profile, approval_status: "pending", rejection_reason: null };
        return HttpResponse.json(state.profile);
      }),
    );
    const { user } = renderApp("/provider");
    expect(await screen.findByText("Please add your licence number.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Send again" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Send again" }),
    );
    expect(await screen.findByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Send again" })).not.toBeInTheDocument();
  });

  it("lets a suspended provider look, but not change anything", async () => {
    server.use(
      ...asProvider({ approval_status: "suspended" }).handlers,
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([makeOwnTour()]))),
    );
    renderApp("/provider/tours");
    expect(await screen.findByRole("link", { name: "Valley of the Kings" })).toBeInTheDocument();
    expect(screen.getByText("Your business is suspended")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "New tour" })).not.toBeInTheDocument();
  });

  it("says so when an address doesn't exist", async () => {
    server.use(...asProvider().handlers);
    renderApp("/provider/nonsense");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});

describe("Business profile", () => {
  it("saves changes, and sends an emptied field as nothing", async () => {
    let body: Record<string, unknown> = {};
    const { state, handlers } = asProvider();
    server.use(
      ...handlers,
      http.patch(`${API}/provider/profile`, async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        state.profile = { ...state.profile, ...body };
        return HttpResponse.json(state.profile);
      }),
    );
    const { user } = renderApp("/provider/profile");
    const name = await screen.findByLabelText("Business name");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();
    await user.clear(name);
    await user.type(name, "Nile & Desert Trips");
    await user.clear(screen.getByLabelText(/Location/));
    await user.type(screen.getByLabelText(/Logo address/), "http://example.com/a.png");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Enter an address that starts with https://")).toBeVisible();
    await user.clear(screen.getByLabelText(/Logo address/));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Your business profile is saved.")).toBeInTheDocument();
    expect(body).toMatchObject({
      business_name: "Nile & Desert Trips",
      location: null,
      logo_url: null,
    });
  });

  it("asks before typed changes are lost", async () => {
    server.use(...asProvider().handlers, ...nothingSold);
    const { user, router } = renderApp("/provider/profile");
    await user.type(await screen.findByLabelText(/About your business/), "Since 1998");
    const menu = screen.getByRole("navigation", { name: "Provider" });
    await user.click(within(menu).getByRole("link", { name: "Tours" }));
    const dialog = await screen.findByRole("dialog", { name: "Leave without saving?" });
    await user.click(within(dialog).getByRole("button", { name: "Stay here" }));
    expect(router.state.location.pathname).toBe("/provider/profile");
    expect(screen.getByLabelText(/About your business/)).toHaveValue("Since 1998");

    await user.click(within(menu).getByRole("link", { name: "Tours" }));
    await user.click(await screen.findByRole("button", { name: "Leave without saving" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/provider/tours"));
  });
});
