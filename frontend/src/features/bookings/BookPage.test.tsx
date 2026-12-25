import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { components } from "@/api/schema";
import { BOOKING_ID, makeBooking } from "@/test/bookings";
import { FLEXIBLE, MODERATE } from "@/test/cancellation";
import { API, apiError, makeUser, page, signedInAs, tokenFor } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";
import { makeTour } from "@/test/tours";

type TourDate = components["schemas"]["PublicTourDateOut"];

const TOUR = makeTour();
const PATH = `/tours/${TOUR.id}/${TOUR.slug}/book`;
const FIRST: TourDate = {
  id: "a",
  date: "2099-12-20",
  start_time: "09:00",
  starts_at: "2099-12-20T07:00:00Z",
  ends_at: "2099-12-20T22:00:00Z",
  time_zone: "Africa/Cairo",
  available_capacity: 3,
};
const SECOND: TourDate = {
  id: "b",
  date: "2099-12-27",
  start_time: "09:00",
  starts_at: "2099-12-27T07:00:00Z",
  ends_at: "2099-12-27T22:00:00Z",
  time_zone: "Africa/Cairo",
  available_capacity: 12,
};
const FULL: TourDate = {
  id: "full",
  date: "2099-12-30",
  start_time: "09:00",
  starts_at: "2099-12-30T07:00:00Z",
  ends_at: "2099-12-30T22:00:00Z",
  time_zone: "Africa/Cairo",
  available_capacity: 0,
};
const DATES = [FIRST, SECOND, FULL];

function serve(dates = DATES) {
  server.use(
    http.get(`${API}/tours/${TOUR.id}`, () => HttpResponse.json(TOUR)),
    http.get(`${API}/tours/${TOUR.id}/dates`, () => HttpResponse.json(dates)),
    http.get(`${API}/tours/${TOUR.id}/reviews`, () => HttpResponse.json(page([]))),
  );
}

interface Sent {
  key: string | null;
  body: Record<string, unknown>;
}

/** Answers booking requests in turn, the last answer again and again, and records them. */
function answer(...answers: (() => ReturnType<typeof apiError>)[]): Sent[] {
  const sent: Sent[] = [];
  server.use(
    http.post(`${API}/bookings`, async ({ request }) => {
      const reply = answers[Math.min(sent.length, answers.length - 1)] ?? booked;
      sent.push({
        key: request.headers.get("Idempotency-Key"),
        body: (await request.json()) as Record<string, unknown>,
      });
      return reply();
    }),
    http.get(`${API}/bookings/${BOOKING_ID}`, () => HttpResponse.json(makeBooking())),
  );
  return sent;
}

const booked = () => HttpResponse.json(makeBooking(), { status: 201 });

describe("Booking form", () => {
  beforeEach(() => {
    server.use(...signedInAs(makeUser({ phone: "+20100" })));
    serve();
  });

  // The footer has a "Travelers" list too.
  const travelers = () => screen.getByRole("textbox", { name: "Travelers" });
  const send = () => screen.getByRole("button", { name: "Send request" });

  it("goes from a date on the tour page to a sent request", async () => {
    const sent = answer(booked);
    const { user, router } = renderApp(PATH.replace("/book", ""));
    await user.click(await screen.findByRole("radio", { name: /Dec 27, 2099/ }));
    await user.click(screen.getAllByRole("link", { name: "Request to book" })[0] as HTMLElement);

    expect(await screen.findByLabelText("Date")).toHaveValue("b");
    expect(screen.getByLabelText("Full name")).toHaveValue("Mona Hassan");
    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    expect(screen.getByRole("complementary", { name: "Summary" })).toHaveTextContent("$130");
    await user.type(screen.getByLabelText(/Note for the provider/), " One vegetarian ");
    await user.click(send());

    expect(
      await screen.findByRole("heading", { name: "Your request is sent" }),
    ).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    expect(sent[0]?.key).toMatch(/^[0-9a-f-]{36}$/);
    expect(sent[0]?.body).toEqual({
      tour_id: TOUR.id,
      tour_date_id: "b",
      number_of_travelers: 2,
      contact_name: "Mona Hassan",
      contact_email: "mona@example.com",
      contact_phone: "+20100",
      traveler_note: "One vegetarian",
      cancellation_policy_id: FLEXIBLE.policy_id,
      price_per_person: TOUR.price_per_person,
    });
    expect(router.state.location.pathname).toBe(`/account/bookings/${BOOKING_ID}/confirmation`);
    // Back leads to the tour, not to the form.
    await router.navigate(-1);
    expect(router.state.location.pathname).toBe(PATH.replace("/book", ""));
  });

  it("asks visitors to log in and comes back with the date", async () => {
    server.use(
      http.post(`${API}/auth/refresh`, () => apiError(401, "UNAUTHENTICATED")),
      http.post(`${API}/auth/login`, () => HttpResponse.json(tokenFor(makeUser()))),
    );
    const { user } = renderApp(`${PATH}?date=b`);
    await user.type(await screen.findByLabelText("Email"), "mona@example.com");
    await user.type(screen.getByLabelText("Password"), "Passw0rd!");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByLabelText("Date")).toHaveValue("b");
  });

  it("leads back to the month of a date that is gone", async () => {
    const { user } = renderApp(`${PATH}?date=closed&month=2099-12`);
    await screen.findByText("That date can't be booked any more. Choose another one.");
    await user.click(screen.getByRole("link", { name: "Back to the tour" }));
    expect(await screen.findByRole("combobox", { name: "Month" })).toHaveValue("2099-12");
  });

  it("checks the details before sending", async () => {
    const sent = answer(booked);
    const { user } = renderApp(PATH);
    await user.clear(await screen.findByLabelText("Full name"));
    await user.click(send());
    expect(await screen.findByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByLabelText("Date")).toHaveAccessibleDescription("Choose a date.");

    await user.type(screen.getByLabelText("Full name"), "Mona");
    await user.selectOptions(screen.getByLabelText("Date"), "a");
    await user.clear(travelers());
    await user.type(travelers(), "4");
    await user.click(send());
    expect(await screen.findByText("Only 3 places are left on this date.")).toBeInTheDocument();

    await user.clear(travelers());
    await user.type(travelers(), "two");
    expect(await screen.findByText("Enter how many people are coming.")).toBeInTheDocument();
    expect(sent).toHaveLength(0);

    // More places on another date make the same number right again.
    await user.clear(travelers());
    await user.type(travelers(), "4");
    await user.selectOptions(screen.getByLabelText("Date"), "b");
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(1));
  });

  it("sends the same key again after a lost connection, and a new one for new details", async () => {
    const sent = answer(
      () => HttpResponse.error() as HttpResponse<null>,
      () => apiError(409, "TOO_MANY_OPEN_REQUESTS"),
      booked,
    );
    const { user } = renderApp(`${PATH}?date=a`);
    await screen.findByLabelText("Date");
    await user.click(send());
    expect(await screen.findByRole("alert")).toHaveTextContent("you won't be booked twice");
    await user.click(send());
    expect(await screen.findByRole("link", { name: "See my bookings" })).toHaveAttribute(
      "href",
      "/account/bookings",
    );
    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent[1]?.key).toBe(sent[0]?.key);
    expect(sent[2]?.key).not.toBe(sent[0]?.key);
  });

  it("keeps the key while it is unclear whether the first request arrived", async () => {
    const sent = answer(
      () => {
        // It was saved, and took the last places. The answer got lost.
        serve([{ ...FIRST, available_capacity: 0 }]);
        return HttpResponse.error() as HttpResponse<null>;
      },
      () => apiError(503, "DB_UNAVAILABLE"),
      () => apiError(409, "IDEMPOTENCY_CONFLICT"),
    );
    const { user, queryClient } = renderApp(`${PATH}?date=a`);
    await screen.findByLabelText("Date");
    await user.click(send());
    await screen.findByText(/We don't know if your request arrived/);
    // Coming back online loads the places again. The own ones must not block sending it again.
    await queryClient.refetchQueries({ queryKey: ["tours"] });
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(2));
    await waitFor(() => expect(send()).toBeEnabled());

    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    await user.click(send());
    expect(await screen.findByText(/Your earlier request did arrive/)).toBeInTheDocument();
    expect(new Set(sent.map(({ key }) => key)).size).toBe(1);
  });

  it("shows a policy that changed meanwhile before asking again", async () => {
    const sent = answer(
      () => apiError(409, "CANCELLATION_POLICY_CHANGED", { cancellation_terms: MODERATE }),
      booked,
    );
    const { user, queryClient } = renderApp(`${PATH}?date=b`);
    await screen.findByLabelText("Date");
    await user.type(screen.getByLabelText(/Note for the provider/), "One vegetarian");
    await user.click(send());
    expect(await screen.findByRole("alert")).toHaveTextContent('policy to "Moderate"');
    const terms = screen.getByRole("region", { name: "Cancellation" });
    expect(terms).toHaveTextContent("Moderate. Free until a week before.");
    expect(terms).toHaveTextContent("$32.50 (50%)");
    // The page's own data is a minute old, and still has the policy from before.
    await queryClient.refetchQueries({ queryKey: ["tours"] });
    expect(terms).toHaveTextContent("Moderate.");
    expect(sent).toHaveLength(1);

    await user.click(send());
    await screen.findByRole("heading", { name: "Your request is sent" });
    expect(sent.map(({ body }) => body.cancellation_policy_id)).toEqual([
      FLEXIBLE.policy_id,
      MODERATE.policy_id,
    ]);
    expect(sent[1]?.body.traveler_note).toBe("One vegetarian");
    expect(sent[1]?.key).not.toBe(sent[0]?.key);
  });

  it("shows a price that changed meanwhile before asking again", async () => {
    const sent = answer(
      () => apiError(409, "PRICE_CHANGED", { price_per_person: "99.00", currency: "USD" }),
      booked,
    );
    const { user, queryClient } = renderApp(`${PATH}?date=b`);
    await screen.findByLabelText("Date");
    await user.click(send());
    expect(await screen.findByRole("alert")).toHaveTextContent("price of this date has changed");
    await queryClient.refetchQueries({ queryKey: ["tours"] });
    expect(screen.getAllByText(/\$99/).length).toBeGreaterThan(0);
    expect(sent).toHaveLength(1);
    await user.click(send());
    await screen.findByRole("heading", { name: "Your request is sent" });
    expect(sent.map(({ body }) => body.price_per_person)).toEqual([TOUR.price_per_person, "99.00"]);
  });

  it("follows the price of the chosen date", async () => {
    serve([
      { ...FIRST, price_per_person: "80.00" },
      { ...SECOND, price_per_person: "60.00" },
    ]);
    const sent = answer(booked);
    const { user } = renderApp(PATH);
    const summary = await screen.findByRole("complementary", { name: "Summary" });
    expect(summary).toHaveTextContent("From $60 per person");
    expect(summary).not.toHaveTextContent("Total");
    expect(screen.getByRole("option", { name: /Dec 20, 2099.*\$80/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "One more traveler" }));
    await user.selectOptions(screen.getByLabelText("Date"), "b");
    expect(summary).toHaveTextContent("Total$120");
    await user.selectOptions(screen.getByLabelText("Date"), "a");
    expect(summary).toHaveTextContent("2 travelers, $80 each");
    expect(summary).toHaveTextContent("Total$160");
    expect(summary).toHaveTextContent("After that, until the start$160 (100%)");
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.body.price_per_person).toBe("80.00");
  });

  it("keeps a new price for the date it is about, and not for the others", async () => {
    serve([
      { ...FIRST, price_per_person: "80.00" },
      { ...SECOND, price_per_person: "60.00" },
    ]);
    const sent = answer(
      () => apiError(409, "PRICE_CHANGED", { price_per_person: "99.00", currency: "USD" }),
      () => apiError(409, "PRICE_CHANGED", { price_per_person: "70.00", currency: "USD" }),
      booked,
    );
    const { user } = renderApp(`${PATH}?date=a`);
    const summary = await screen.findByRole("complementary", { name: "Summary" });
    await user.click(send());
    await waitFor(() => expect(summary).toHaveTextContent("Total$99"));
    await user.selectOptions(screen.getByLabelText("Date"), "b");
    expect(summary).toHaveTextContent("Total$60");
    await user.click(send());
    await waitFor(() => expect(summary).toHaveTextContent("Total$70"));
    // Both answers count, each for its own date.
    await user.selectOptions(screen.getByLabelText("Date"), "a");
    expect(summary).toHaveTextContent("Total$99");
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(3));
    expect(sent.map(({ body }) => body.price_per_person)).toEqual(["80.00", "60.00", "99.00"]);
  });

  it("sends the same policy again while it is unclear whether the first request arrived", async () => {
    const sent = answer(() => {
      server.use(
        http.get(`${API}/tours/${TOUR.id}`, () =>
          HttpResponse.json({ ...TOUR, cancellation_terms: MODERATE }),
        ),
      );
      return HttpResponse.error() as HttpResponse<null>;
    }, booked);
    const { user, queryClient } = renderApp(`${PATH}?date=b`);
    await screen.findByLabelText("Date");
    await user.click(send());
    await screen.findByText(/We don't know if your request arrived/);
    await queryClient.refetchQueries({ queryKey: ["tours"] });
    await user.click(send());
    await waitFor(() => expect(sent).toHaveLength(2));
    expect(sent[1]).toEqual(sent[0]);
  });

  it("moves to a field that only the API refuses", async () => {
    answer(() =>
      apiError(422, "VALIDATION_ERROR", [
        { field: "contact_email", reason: "Not a real address." },
      ]),
    );
    const { user } = renderApp(`${PATH}?date=a`);
    await screen.findByLabelText("Date");
    await user.click(send());
    expect(await screen.findByText("Not a real address.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByLabelText("Email")).toHaveFocus());
  });

  it("checks the group again when the date changes, and tells what cancelling costs", async () => {
    serve([FIRST, SECOND]);
    const { user } = renderApp(`${PATH}?date=a`);
    const cost = () => screen.getByRole("table", { name: /Penalty for cancelling/ });
    await screen.findByLabelText("Date");
    expect(cost()).toHaveTextContent("Until Sat, Dec 19, 2099, 9:00 AM (Cairo time)Free");
    expect(cost()).toHaveTextContent("After that, until the start$65 (100%)");
    await user.clear(travelers());
    await user.type(travelers(), "4");
    await user.click(send());
    expect(await screen.findByText("Only 3 places are left on this date.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Date"), "b");
    await waitFor(() => expect(screen.queryByText(/Only 3 places/)).not.toBeInTheDocument());
    expect(cost()).toHaveTextContent("Until Sat, Dec 26, 2099");
    expect(cost()).toHaveTextContent("After that, until the start$260 (100%)");
  });

  it.each([
    [1, travelers, "Only 1 place is left on this date."],
    [0, () => screen.getByLabelText("Date"), "This date is sold out now. Choose another one."],
  ])("explains that only %s places are left by now", async (available, field, message) => {
    answer(() => {
      serve([{ ...FIRST, available_capacity: available }, SECOND]);
      return apiError(409, "INSUFFICIENT_CAPACITY", { requested: 3, available });
    });
    const { user } = renderApp(`${PATH}?date=a`);
    await user.clear(await screen.findByRole("textbox", { name: "Travelers" }));
    await user.type(travelers(), "3");
    await user.click(send());

    expect(await screen.findByText(message)).toBeInTheDocument();
    await waitFor(() => expect(field()).toHaveFocus());
    // The list now shows what is left.
    expect(
      await screen.findByRole("option", {
        name: available
          ? /Dec 20, 2099, 9:00 AM \(1 place left\)/
          : /Dec 20, 2099, 9:00 AM \(sold out\)/,
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(message)).toBeInTheDocument();
  });

  it.each(["gone", "full"])("stays usable with a date that is %s", async (date) => {
    renderApp(`${PATH}?date=${date}`);
    expect(await screen.findByRole("alert")).toHaveTextContent("That date can't be booked");
    expect(screen.getByLabelText("Date")).toHaveValue("");
  });

  it("says so when no date has places", async () => {
    serve([FULL]);
    renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "No places are open right now" }),
    ).toBeInTheDocument();
  });

  it("explains a tour that is gone", async () => {
    server.use(http.get(`${API}/tours/*`, () => apiError(404, "NOT_FOUND")));
    renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "This tour is not available" }),
    ).toBeInTheDocument();
  });
});

describe("Booking from the tour page", () => {
  it("is not offered to providers, whom the API would refuse", async () => {
    server.use(...signedInAs(makeUser({ role: "provider" })));
    serve();
    renderApp(PATH.replace("/book", ""));
    expect(await screen.findByText("Only traveler accounts can book tours.")).toBeInTheDocument();
    const dates = screen.getByRole("region", { name: "Dates" });
    expect(await within(dates).findByText("3 places left")).toBeInTheDocument();
    expect(within(dates).queryByRole("link")).not.toBeInTheDocument();
  });

  it("lets people choose open dates only", async () => {
    serve();
    renderApp(PATH.replace("/book", ""));
    const dates = await screen.findAllByRole<HTMLInputElement>("radio");
    expect(dates.filter((date) => !date.disabled)).toHaveLength(2);
  });
});
