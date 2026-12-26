import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, apiError, page } from "@/test/handlers";
import { serveMedia } from "@/test/media";
import {
  asProvider,
  makeBalance,
  makeOwnTour,
  makeProviderBooking,
  nothingSold,
} from "@/test/provider";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const VISITS = {
  first_day: "2026-12-20",
  last_day: "2026-12-21",
  counting_since: "2026-12-01",
  updated_at: "2026-12-22T10:00:00Z",
  by: "day",
  figures: [{ name: "visits", value: 1200, previous: 900 }],
  value: [],
  series: [
    { start: "2026-12-20", values: { visits: 700 } },
    { start: "2026-12-21", values: { visits: 500 } },
  ],
};

describe("Provider dashboard", () => {
  it("shows what needs an answer first, the most urgent on top", async () => {
    server.use(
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
              ? makeProviderBooking({
                  id: "3",
                  status: "accepted",
                  date: "2020-01-01",
                  starts_at: "2020-01-01T07:00:00Z",
                  ends_at: "2020-01-01T22:00:00Z",
                })
              : makeProviderBooking({ id: "4", status: "accepted" }),
          ]),
        );
      }),
      ...asProvider().handlers,
    );
    renderApp("/provider");

    const requests = await screen.findByRole("region", { name: "Waiting for your answer" });
    const rows = within(requests).getAllByRole("article");
    expect(rows[0]).toHaveTextContent("Sooner");
    expect(rows[1]).toHaveTextContent("Later");
    expect(rows[0]).toHaveTextContent(/\d+ days leftAnswer/);
    expect(screen.getByRole("region", { name: "Trips to mark as completed" })).toHaveTextContent(
      "Mark as completed",
    );
    expect(screen.getByRole("region", { name: "Tours that need changes" })).toHaveTextContent(
      "Blurry tour",
    );
    expect(screen.getByRole("region", { name: "Next trips" })).toBeInTheDocument();
    expect(screen.queryByText(/Nothing needs your answer/)).not.toBeInTheDocument();
  });

  it("shows the numbers of the business, each with its way there", async () => {
    server.use(
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([makeOwnTour()]))),
      http.get(`${API}/provider/bookings`, ({ request }) => {
        const pending = new URL(request.url).searchParams.get("status") === "pending";
        return HttpResponse.json(page(pending ? [makeProviderBooking()] : []));
      }),
      http.get(`${API}/provider/balance`, () =>
        HttpResponse.json(makeBalance({ ready: "4500.00", mode: "test" })),
      ),
      http.get(`${API}/provider/analytics/overview`, () => HttpResponse.json(VISITS)),
      ...asProvider().handlers,
    );
    renderApp("/provider");
    const numbers = within(await screen.findByRole("list", { name: "Your business now" }));
    for (const [name, href] of [
      [/^Waiting for you 1 First: \d+ days left$/, "/provider/bookings?status=pending"],
      [/^Trips ahead 0 No accepted bookings yet$/, "/provider/bookings?status=accepted"],
      [/^Visits 1,200 Last 30 days$/, "/provider/insights"],
      [/^Ready for payout EGP\s4,500 Test mode, no real money$/, "/provider/earnings"],
    ] as const)
      expect(await numbers.findByRole("link", { name })).toHaveAttribute("href", href);
    expect(screen.getByRole("region", { name: "How many people look" })).toHaveTextContent(
      "The same numbers are on the Insights page",
    );
  });

  it("shows the work when the other numbers don't load", async () => {
    server.use(
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([makeOwnTour()]))),
      http.get(`${API}/provider/bookings`, () => HttpResponse.json(page([makeProviderBooking()]))),
      http.get(`${API}/provider/balance`, () => apiError(403, "FORBIDDEN")),
      http.get(`${API}/provider/analytics/overview`, () => apiError(403, "FORBIDDEN")),
      ...asProvider().handlers,
    );
    renderApp("/provider");
    expect(
      await screen.findByRole("region", { name: "Waiting for your answer" }),
    ).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: /^Visits Didn't load$/ })).toBeVisible();
    expect(screen.getByRole("link", { name: /^Ready for payout Didn't load$/ })).toBeVisible();
    expect(screen.queryByRole("region", { name: "How many people look" })).not.toBeInTheDocument();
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

  it("looks through all requests for the most urgent one", async () => {
    server.use(
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([makeOwnTour()]))),
      http.get(`${API}/provider/bookings`, ({ request }) => {
        const query = new URL(request.url).searchParams;
        if (query.get("status") !== "pending") return HttpResponse.json(page([]));
        return HttpResponse.json(
          query.get("cursor")
            ? page([
                makeProviderBooking({
                  id: "old",
                  contact_name: "Asked first",
                  answer_due_at: "2099-01-01T10:00:00Z",
                }),
              ])
            : page([makeProviderBooking({ contact_name: "Asked last" })], "next"),
        );
      }),
      ...asProvider().handlers,
    );
    renderApp("/provider");
    const requests = await screen.findByRole("region", { name: "Waiting for your answer" });
    expect(within(requests).getAllByRole("article")[0]).toHaveTextContent("Asked first");
  });

  it("offers another try when it doesn't load", async () => {
    let works = false;
    server.use(
      http.get(`${API}/provider/tours`, () => HttpResponse.json(page([]))),
      http.get(`${API}/provider/bookings`, () =>
        works ? HttpResponse.json(page([])) : apiError(403, "FORBIDDEN"),
      ),
      ...asProvider().handlers,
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
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("Your business profile is saved.")).toBeInTheDocument();
    expect(body).toEqual({
      business_name: "Nile & Desert Trips",
      location: null,
    });
  });

  it("uploads a logo, says why one fails, and removes it", async () => {
    const bodies: unknown[] = [];
    const { state, handlers } = asProvider();
    const media = serveMedia({ failing: ["broken.png"] });
    server.use(
      ...handlers,
      ...media.handlers,
      http.patch(`${API}/provider/profile`, async ({ request }) => {
        const body = (await request.json()) as { logo_media_id: string | null };
        bodies.push(body);
        const logo_url = body.logo_media_id && `https://photos.test/${body.logo_media_id}.webp`;
        state.profile = { ...state.profile, logo_url };
        return HttpResponse.json(state.profile);
      }),
    );
    const { user } = renderApp("/provider/profile");
    const picker = await screen.findByLabelText("Logo file");
    await user.upload(picker, new File(["x"], "broken.png", { type: "image/png" }));
    expect(await screen.findByText(/The logo was not saved. This isn't a JPEG/)).toBeVisible();
    expect(bodies).toEqual([]);

    await user.upload(picker, new File(["x"], "logo.png", { type: "image/png" }));
    expect(await screen.findByText("Your logo is saved.")).toBeVisible();
    expect(screen.getByRole("img", { name: "Your logo" })).toHaveAttribute(
      "src",
      "https://photos.test/media-2.webp",
    );

    await user.click(screen.getByRole("button", { name: "Remove the logo" }));
    await user.click(await screen.findByRole("button", { name: "Remove logo" }));
    expect(await screen.findByText("Your logo is removed.")).toBeVisible();
    expect(screen.queryByRole("img", { name: "Your logo" })).not.toBeInTheDocument();
    expect(bodies).toEqual([{ logo_media_id: "media-2" }, { logo_media_id: null }]);
  });

  it("logs out only when the person leaves the unsaved changes", async () => {
    let loggedOut = 0;
    server.use(
      http.post(`${API}/auth/logout`, () => {
        loggedOut += 1;
        return new HttpResponse(null, { status: 204 });
      }),
      ...asProvider().handlers,
    );
    const { user, router } = renderApp("/provider/profile");
    const about = await screen.findByLabelText(/About your business/);
    await user.type(about, "Since 1998");
    const logOut = async () => {
      await user.click(screen.getByRole("button", { name: /Account menu/ }));
      await user.click(await screen.findByRole("menuitem", { name: "Log out" }));
    };
    await logOut();
    await user.click(await screen.findByRole("button", { name: "Stay here" }));
    expect(about).toHaveValue("Since 1998");
    expect(loggedOut).toBe(0);

    await logOut();
    await user.click(await screen.findByRole("button", { name: "Leave without saving" }));
    expect(
      await within(screen.getByRole("banner")).findByRole("link", { name: "Log in" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(loggedOut).toBe(1));
    expect(router.state.location).toMatchObject({ pathname: "/", state: null });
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
    expect(within(menu).getByRole("link", { name: "Tours" })).toHaveFocus();

    await user.click(within(menu).getByRole("link", { name: "Tours" }));
    await user.click(await screen.findByRole("button", { name: "Leave without saving" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/provider/tours"));
  });
});
