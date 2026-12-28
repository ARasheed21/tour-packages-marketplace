import { act, screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import { asAdmin } from "@/test/admin";
import { makeAnalytics } from "@/test/analytics";
import { BOOKING_ID, makeBooking } from "@/test/bookings";
import { API, apiError, makeUser, page, signedInAs, tokenFor } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { makeAnswer, serveSearch } from "@/test/search";
import { server } from "@/test/server";
import { makeCard, makeTour } from "@/test/tours";

import { createAnalytics } from "./core";
import { pageAt } from "./pages";

const TOUR = makeTour();
const TOUR_PATH = `/tours/${TOUR.id}/${TOUR.slug}`;
const BOOK_PATH = `${TOUR_PATH}/book`;
const PRICE = { price: "65.00" };
const DATE: components["schemas"]["PublicTourDateOut"] = {
  id: "01a26763-cfcd-7502-80a1-227baac96a01",
  date: "2099-12-20",
  start_time: "09:00",
  starts_at: "2099-12-20T07:00:00Z",
  ends_at: "2099-12-20T22:00:00Z",
  time_zone: "Africa/Cairo",
  available_capacity: 5,
};
const LATER = { ...DATE, id: "01a26763-cfcd-7502-80a1-227baac96a02", date: "2099-12-27" };

beforeEach(() =>
  server.use(
    http.get(`${API}/tours/${TOUR.id}`, () => HttpResponse.json(TOUR)),
    http.get(`${API}/tours/${TOUR.id}/dates`, () => HttpResponse.json([DATE, LATER])),
    http.get(`${API}/tours/${TOUR.id}/reviews`, () => HttpResponse.json(page([]))),
  ),
);

const heading = (name: string | RegExp) => screen.findByRole("heading", { level: 1, name });

describe("pages", () => {
  it.each([
    ["/", "home"],
    ["/tours", "tours"],
    [TOUR_PATH, "tour"],
    [`/tours/${TOUR.id}`, "tour"],
    [BOOK_PATH, "book"],
    ["/account/profile", "account"],
    ["/account/bookings", "bookings"],
    ["/account/bookings/b1/confirmation", "bookings"],
    ["/notifications/settings", "notifications"],
    ["/reset-password", "reset_password"],
    ["/no/such/page", "other"],
  ])("knows %s as %s", (path, name) => expect(pageAt(path)).toBe(name));

  it("counts each page once, also the first one and one that is opened again", async () => {
    const { analytics, pages } = makeAnalytics();
    const { router } = renderApp("/privacy", { analytics });
    await heading("Privacy");
    await act(() => router.navigate("/tours"));
    await heading("Tours");
    await act(() => router.navigate("/tours?destination=luxor")); // the same page, filtered
    await heading("Tours in Luxor");
    await act(() => router.navigate("/privacy"));
    await heading("Privacy");
    expect(pages()).toEqual(["privacy", "tours", "privacy"]);
  });

  it("doesn't count an address that gets corrected, or that only leads to the login", async () => {
    const { analytics, pages } = makeAnalytics();
    const { router } = renderApp(`/tours/${TOUR.id}/old-name`, { analytics });
    await waitFor(() => expect(router.state.location.pathname).toBe(TOUR_PATH));
    await act(() => router.navigate(BOOK_PATH));
    await heading("Log in");
    expect(pages()).toEqual(["tour", "login"]);
  });
});

describe("tours", () => {
  it("counts a tour once it is on screen, and not again when it loads again", async () => {
    const { analytics, named } = makeAnalytics();
    const { queryClient } = renderApp(TOUR_PATH, { analytics });
    await heading(TOUR.title);
    server.use(
      http.get(`${API}/tours/${TOUR.id}`, () => HttpResponse.json({ ...TOUR, title: "Renamed" })),
    );
    await act(() => queryClient.refetchQueries({ queryKey: ["tours"] }));
    await heading("Renamed");
    expect(named("tour_viewed")).toEqual([
      { name: "tour_viewed", subjectId: TOUR.id, props: PRICE },
    ]);
  });

  it("doesn't count a tour that is gone", async () => {
    server.use(http.get(`${API}/tours/${TOUR.id}`, () => apiError(404, "NOT_FOUND")));
    const { analytics, events } = makeAnalytics();
    renderApp(TOUR_PATH, { analytics });
    await heading("This tour is not available");
    expect(events.map(({ name }) => name)).toEqual(["page_opened"]);
  });

  it("counts a search once for each set of filters, without the words", async () => {
    server.use(
      http.get(`${API}/tours`, ({ request }) =>
        HttpResponse.json(page(request.url.includes("q=") ? [] : [makeCard()])),
      ),
    );
    const { analytics, events, named } = makeAnalytics();
    const { router } = renderApp("/tours", { analytics });
    await screen.findByText("1 tour");
    await act(() => router.navigate("/tours?q=0100+123+Mona"));
    await screen.findByRole("heading", { name: "No tours match your search" });
    await act(() => router.navigate("/tours?destination=luxor&min_price=20&sort=price_asc"));
    await screen.findByText("1 tour");
    await act(() => router.navigate("/tours"));
    await screen.findByText("1 tour");

    const plain = { sort: "newest", has_words: false, results: "1-5" };
    expect(named("tours_searched").map(({ props }) => props)).toEqual([
      plain,
      { ...plain, has_words: true, results: "0" },
      { ...plain, destination: "luxor", min_price: "20", sort: "price_asc" },
    ]);
    expect(JSON.stringify(events)).not.toContain("Mona");
  });

  it("counts a sentence once, with what was understood and never the words", async () => {
    const { handler } = serveSearch({
      "Mona in Luxor": makeAnswer({ destination: "luxor", max_price: "90.00", words: "mona" }),
      "sushi for Mona": makeAnswer({ words: "sushi mona" }, { closest_only: true }),
    });
    server.use(handler);
    const { analytics, events, named } = makeAnalytics();
    const { user, router } = renderApp("/tours?ask=Mona+in+Luxor", { analytics });
    await screen.findByText("1 tour");
    await user.selectOptions(screen.getByLabelText("Sort by"), "Lowest price");
    await act(() => router.navigate("/tours?ask=sushi+for+Mona"));
    await screen.findByText(/closest tours/);
    expect(named("tours_searched").map(({ props }) => props)).toEqual([
      {
        by_sentence: true,
        has_words: true,
        destination: "luxor",
        max_price: "90",
        results: "1-5",
      },
      { by_sentence: true, has_words: true, results: "0" },
    ]);
    expect(JSON.stringify(events)).not.toMatch(/mona|sushi/i);
  });
});

describe("booking", () => {
  const send = () => screen.getByRole("button", { name: "Send request" });
  const choice = (group: number, item_id = DATE.id) => ({ item_id, group });

  it("goes from the tour through the login to a sent request", async () => {
    server.use(
      http.post(`${API}/auth/login`, () => HttpResponse.json(tokenFor(makeUser()))),
      http.post(`${API}/bookings`, () => HttpResponse.json(makeBooking(), { status: 201 })),
      http.get(`${API}/bookings/${BOOKING_ID}`, () => HttpResponse.json(makeBooking())),
    );
    const { analytics, events, allowed } = makeAnalytics();
    const { user } = renderApp(TOUR_PATH, { analytics });
    await screen.findByRole("radio", { name: /Dec 20, 2099/, checked: true });
    await user.click(screen.getAllByRole("link", { name: "Request to book" })[0] as HTMLElement);
    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.type(screen.getByLabelText("Password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    await screen.findByLabelText("Date");
    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    await user.click(send());
    await screen.findByRole("heading", { name: "Your request is sent" });

    const about = { subjectId: TOUR.id };
    expect(events).toEqual([
      { name: "page_opened", props: { page: "tour" } },
      { name: "tour_viewed", ...about, props: PRICE },
      { name: "page_opened", props: { page: "login" } },
      { name: "sign_in_asked", ...about },
      { name: "booking_form_opened", ...about, props: PRICE },
      { name: "page_opened", props: { page: "book" } },
      { name: "quote_seen", ...about, props: { ...choice(2), ...PRICE } },
      { name: "booking_sent", ...about, props: { ...choice(2), ...PRICE } },
      { name: "page_opened", props: { page: "bookings" } },
    ]);
    expect(allowed).toEqual([null, true]);
  });

  it("counts a date and group that stay for a moment, not those on the way", async () => {
    server.use(...signedInAs(makeUser()));
    const { analytics, named } = makeAnalytics();
    const { user } = renderApp(BOOK_PATH, { analytics });
    await user.selectOptions(await screen.findByLabelText("Date"), DATE.id);
    await user.selectOptions(screen.getByLabelText("Date"), LATER.id);
    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    expect(named("quote_seen")).toEqual([]);
    await waitFor(() => expect(named("quote_seen")).toHaveLength(1));

    const travelers = screen.getByRole("textbox", { name: "Travelers" });
    await user.clear(travelers);
    await user.type(travelers, "9"); // more than there are places
    await new Promise((resolve) => setTimeout(resolve, 2_300));
    await user.clear(travelers);
    await user.type(travelers, "3"); // as before
    await new Promise((resolve) => setTimeout(resolve, 2_300));
    expect(named("quote_seen").map(({ props }) => props)).toEqual([
      { ...choice(3, LATER.id), ...PRICE },
    ]);
  });

  it.each([
    [409, "INSUFFICIENT_CAPACITY", "sold_out"],
    [422, "GROUP_TOO_LARGE", "group_too_large"],
    [409, "TOUR_DATE_UNAVAILABLE", "date_closed"],
    [409, "TOO_MANY_OPEN_REQUESTS", "too_many_requests"],
    [422, "VALIDATION_ERROR", "other"],
    [409, "IDEMPOTENCY_CONFLICT", null], // the earlier one did arrive
    [503, "DB_UNAVAILABLE", null], // nobody knows
  ])("counts the refusal %s %s as %s", async (status, code, reason) => {
    server.use(
      ...signedInAs(makeUser()),
      http.post(`${API}/bookings`, () => apiError(status, code)),
    );
    const { analytics, named } = makeAnalytics();
    const { user } = renderApp(`${BOOK_PATH}?date=${DATE.id}`, { analytics });
    await screen.findByLabelText("Date");
    await user.click(send());
    await waitFor(() => expect(named("quote_seen")).toHaveLength(1));
    await waitFor(() => expect(send()).toBeEnabled());
    await waitFor(() =>
      expect(named("booking_refused").map(({ props }) => props)).toEqual(
        reason ? [{ ...choice(1), reason }] : [],
      ),
    );
    expect(named("booking_sent")).toEqual([]);
  });

  it("knows only a booking form as a reason to log in", async () => {
    const { analytics, named } = makeAnalytics();
    renderApp("/login?next=%2Faccount%2Fbookings", { analytics });
    await heading("Log in");
    expect(named("sign_in_asked")).toEqual([]);
  });
});

describe("who is counted", () => {
  /** The real thing, up to the network. */
  function collect() {
    const calls: { headers: Headers; body: string }[] = [];
    server.use(
      http.post(`${API}/analytics/events`, async ({ request }) => {
        calls.push({ headers: request.headers, body: await request.text() });
        return new HttpResponse(null, { status: 204 });
      }),
    );
    return { calls, analytics: createAnalytics({ endpoint: "/api/v1/analytics/events" }) };
  }

  it("counts a traveler without saying which one", async () => {
    server.use(...signedInAs(makeUser()));
    const { calls, analytics } = collect();
    renderApp(TOUR_PATH, { analytics });
    await heading(TOUR.title);
    await screen.findByRole("button", { name: /^Account menu/ });
    analytics.flush();
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0]?.headers.has("Authorization")).toBe(false);
    expect(calls[0]?.headers.has("Cookie")).toBe(false);
    expect(calls[0]?.body).toContain('"tour_viewed"');
    expect(calls[0]?.body).not.toMatch(/mona|hassan|0b9f6f5e|access/i);
  });

  it.each([
    ["providers", signedInAs(makeUser({ role: "provider" }))],
    ["admins", asAdmin],
  ])("never counts %s", async (_, signIn) => {
    server.use(...signIn);
    const { calls, analytics } = collect();
    renderApp(TOUR_PATH, { analytics });
    await heading(TOUR.title);
    await screen.findByRole("button", { name: /^Account menu/ });
    analytics.flush();
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(calls).toEqual([]);
  });
});
