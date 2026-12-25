import { screen, waitFor, within } from "@testing-library/react";
import { delay, http, HttpResponse } from "msw";

import { FLEXIBLE, MODERATE } from "@/test/cancellation";
import { API, apiError, page } from "@/test/handlers";
import {
  asProvider,
  catalog,
  makeOwnDate,
  makeOwnTour,
  makePhoto,
  nothingSold,
  TOUR_ID,
} from "@/test/provider";
import { serveMedia } from "@/test/media";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Tour = ReturnType<typeof makeOwnTour>;
const PATH = `/provider/tours/${TOUR_ID}`;
const TOUR_API = `${API}/provider/tours/${TOUR_ID}`;

/** A tour that the test can change, as our team would. Keeps what the page sends. */
function serveTour(overrides: Partial<Tour> = {}) {
  const state = { tour: makeOwnTour(overrides), sent: [] as Record<string, unknown>[] };
  server.use(
    http.get(TOUR_API, () => HttpResponse.json(state.tour)),
    http.patch(TOUR_API, async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      state.sent.push(body);
      state.tour = { ...state.tour, ...body };
      return HttpResponse.json(state.tour);
    }),
    http.post(`${TOUR_API}/submit-review`, () => {
      state.tour = { ...state.tour, status: "pending_review" };
      return HttpResponse.json(state.tour);
    }),
  );
  return state;
}

beforeEach(() => server.use(...asProvider().handlers, ...catalog, ...nothingSold));

/** The dates of the tour, for the warning about a lower price. */
const serveDates = (...dates: ReturnType<typeof makeOwnDate>[]) =>
  server.use(http.get(`${TOUR_API}/dates`, () => HttpResponse.json(dates)));

describe("My tours", () => {
  it("names the listed price when a date of a live tour is cheaper", async () => {
    const tour = { price_per_person: "65.00", from_price: "50.00" };
    server.use(
      http.get(`${API}/provider/tours`, () =>
        HttpResponse.json(
          page([
            makeOwnTour({ ...tour, id: "a", status: "published" }),
            makeOwnTour({ ...tour, id: "b", status: "unpublished" }),
            makeOwnTour({ ...tour, id: "c", status: "published", from_price: "65.00" }),
          ]),
        ),
      ),
    );
    renderApp("/provider/tours");
    const [cheaper, offline, same] = await screen.findAllByRole("article");
    expect(cheaper).toHaveTextContent("$65 per person, listed at $50");
    for (const row of [offline, same]) expect(row).not.toHaveTextContent("listed at");
  });
  it("lists tours with their status, and filters them", async () => {
    server.use(
      http.get(`${API}/provider/tours`, ({ request }) =>
        HttpResponse.json(
          page(
            new URL(request.url).searchParams.get("status")
              ? []
              : [makeOwnTour({ status: "published", price_per_person: null })],
          ),
        ),
      ),
    );
    const { user } = renderApp("/provider/tours");
    const row = await screen.findByRole("article");
    for (const text of ["Valley of the Kings", "Live", "Luxor", "No price yet"])
      expect(row).toHaveTextContent(text);
    await user.click(screen.getByRole("link", { name: "Needs changes" }));
    expect(await screen.findByRole("heading", { name: "No tours here" })).toBeInTheDocument();
  });

  it("creates a draft from a name and opens it", async () => {
    serveTour({ title: "Nile by felucca" });
    let body: unknown;
    server.use(
      http.post(`${API}/provider/tours`, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(makeOwnTour({ title: "Nile by felucca" }), { status: 201 });
      }),
    );
    const { user, router } = renderApp("/provider/tours/new");
    await user.click(await screen.findByRole("button", { name: "Create draft" }));
    expect(await screen.findByText("Give the tour a name.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Name of the tour"), " Nile by felucca ");
    await user.click(screen.getByRole("button", { name: "Create draft" }));
    expect(await screen.findByRole("heading", { name: "Nile by felucca" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe(PATH);
    expect(body).toEqual({ title: "Nile by felucca" });
  });

  it("explains an address that is no tour, or someone else's", async () => {
    server.use(http.get(TOUR_API, () => apiError(404, "NOT_FOUND")));
    const first = renderApp(PATH);
    expect(
      await screen.findByRole("heading", { name: "We couldn't find this tour" }),
    ).toBeInTheDocument();
    first.unmount();
    renderApp("/provider/tours/nonsense");
    expect(
      await screen.findByRole("heading", { name: "We couldn't find this tour" }),
    ).toBeInTheDocument();
  });
});

describe("Tour editor", () => {
  it("sends only what changed, in the form the API wants", async () => {
    const state = serveTour();
    const { user } = renderApp(PATH);
    const included = await screen.findByLabelText(/^Included/);
    await user.type(included, "{Enter}{Enter} Hotel pickup ");
    await user.clear(screen.getByLabelText("Meeting point"));
    await user.clear(screen.getByLabelText(/^Price per person/));
    await user.type(screen.getByLabelText(/^Price per person/), "70.5");
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("All changes are saved.")).toBeInTheDocument();
    expect(state.sent).toEqual([
      {
        included_items: ["Lunch", "Hotel pickup"],
        meeting_point: null,
        price_per_person: "70.5",
      },
    ]);
  });

  it("explains wrong numbers without calling the API", async () => {
    const state = serveTour();
    const { user } = renderApp(PATH);
    for (const [label, text] of [
      [/^Price per person/, "12,50"],
      [/^Length/, "1.5"],
      [/^Largest group/, "0"],
    ] as const) {
      await user.clear(await screen.findByLabelText(label));
      await user.type(screen.getByLabelText(label), text);
    }
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Enter a price above 0/)).toBeInTheDocument();
    expect(screen.getByText(/days from 1 to 365/)).toBeInTheDocument();
    expect(screen.getByText(/people from 1 to 1000/)).toBeInTheDocument();
    expect(state.sent).toEqual([]);
  });

  it("keeps the typed text when saving fails", async () => {
    serveTour();
    server.use(http.patch(TOUR_API, () => HttpResponse.error()));
    const { user } = renderApp(PATH);
    const text = await screen.findByLabelText("Full description");
    await user.type(text, " And stay long.");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("We couldn't reach the server");
    expect(text).toHaveValue("We leave early. And stay long.");
    expect(screen.getByRole("button", { name: "Save changes" })).toBeEnabled();
  });

  it("says what is missing, leads there, and sends once it is complete", async () => {
    const state = serveTour({ meeting_point: null });
    const { user } = renderApp(PATH);
    const panel = within(await screen.findByRole("complementary", { name: "Send for review" }));
    const send = panel.getByRole("button", { name: "Send for review" });
    expect(panel.getByText("One thing is still missing.")).toBeInTheDocument();
    expect(send).toBeDisabled();
    await user.click(panel.getByRole("button", { name: /Meeting point/ }));
    expect(screen.getByLabelText("Meeting point")).toHaveFocus();
    await user.keyboard("Hotel lobby");
    await user.click(send);

    expect(await screen.findByText(/Our team is checking this tour/)).toBeInTheDocument();
    expect(state.sent).toEqual([{ meeting_point: "Hotel lobby" }]);
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    // The details can still be read.
    expect(screen.getByText("Hotel lobby")).toBeInTheDocument();
  });

  it("keeps what was typed when our team locks the tour meanwhile", async () => {
    const state = serveTour();
    server.use(http.patch(TOUR_API, () => apiError(409, "TOUR_NOT_EDITABLE")));
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Name of the tour"), "!");
    state.tour = { ...state.tour, status: "hidden" };
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/Our team has hidden this tour/)).toBeInTheDocument();
    expect(screen.getByLabelText("Name of the tour")).toHaveValue("Valley of the Kings!");
    expect(screen.queryByRole("button", { name: "Save changes" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Discard what I typed" }));
    await waitFor(() =>
      expect(screen.queryByLabelText("Name of the tour")).not.toBeInTheDocument(),
    );
  });

  it("keeps a type that isn't offered any more, and explains when it is refused", async () => {
    serveTour({ category: { id: "old", name: "Old type", slug: "old" } });
    server.use(http.patch(TOUR_API, () => apiError(422, "INVALID_CATEGORY")));
    const { user } = renderApp(PATH);
    const select = await screen.findByLabelText("Type of tour");
    expect(select).toHaveDisplayValue("Old type");
    await waitFor(() => expect(within(select).getAllByRole("option")).toHaveLength(4));
    await user.selectOptions(select, "Desert");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/This type of tour isn't offered any more/)).toBeInTheDocument();
    expect(select).toHaveAttribute("aria-invalid", "true");
  });

  it("keeps the type chosen when the list of types arrives late", async () => {
    serveTour();
    server.use(
      http.get(`${API}/categories`, async () => {
        await delay(150);
        return HttpResponse.json([
          { id: "c2", name: "Desert", slug: "desert", description: null, status: "active" },
          { id: "c1", name: "Culture", slug: "culture", description: null, status: "active" },
        ]);
      }),
    );
    renderApp(PATH);
    const select = await screen.findByLabelText("Type of tour");
    expect(select).toHaveDisplayValue("Culture");
    await within(select).findByRole("option", { name: "Desert" });
    expect(select).toHaveDisplayValue("Culture");
  });

  it("says next to the button why the tour could not be sent", async () => {
    serveTour();
    server.use(http.post(`${TOUR_API}/submit-review`, () => apiError(422, "INVALID_DESTINATION")));
    const { user } = renderApp(PATH);
    const panel = within(await screen.findByRole("complementary", { name: "Send for review" }));
    await user.click(panel.getByRole("button", { name: "Send for review" }));
    expect(await panel.findByRole("alert")).toHaveTextContent("Some fields need attention.");
    await waitFor(() => expect(screen.getByLabelText("Destination")).toHaveFocus());
  });

  it("shows what another tab has saved, next to what was typed", async () => {
    const state = serveTour();
    const { user, queryClient } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Name of the tour"), "!");
    state.tour = { ...state.tour, meeting_point: "At the bridge" };
    await queryClient.invalidateQueries({ queryKey: ["provider"] });
    await waitFor(() =>
      expect(screen.getByLabelText("Meeting point")).toHaveValue("At the bridge"),
    );
    expect(screen.getByLabelText("Name of the tour")).toHaveValue("Valley of the Kings!");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByText("All changes are saved.");
    expect(state.sent).toEqual([{ title: "Valley of the Kings!" }]);
  });

  it("shows the policy of a live tour in a section of its own", async () => {
    serveTour({ status: "published" });
    renderApp(PATH);
    const live = await screen.findByRole("region", { name: "Cancellation" });
    expect(live).toHaveTextContent("Flexible. Free cancellation");
    expect(screen.getByRole("region", { name: "Details" })).not.toHaveTextContent("Flexible");
  });

  it("changes the price of a live tour, and warns when it goes down", async () => {
    const state = serveTour({ status: "published" });
    // The second date has a price of its own, so the tour's price doesn't matter there.
    serveDates(makeOwnDate(), makeOwnDate({ id: "own", price_per_person: "99.00" }));
    const sent: unknown[] = [];
    server.use(
      http.put(`${TOUR_API}/price`, async ({ request }) => {
        const body = (await request.json()) as { price_per_person: string };
        sent.push(body);
        state.tour = { ...state.tour, ...body };
        return HttpResponse.json(state.tour);
      }),
    );
    const { user } = renderApp(PATH);
    const section = await screen.findByRole("region", { name: "Price" });
    expect(section).toHaveTextContent("$65 per person");
    expect(screen.getAllByText(/\$65/)).toHaveLength(1);
    await user.click(within(section).getByRole("button", { name: "Change price" }));
    const dialog = within(await screen.findByRole("dialog"));
    const price = dialog.getByLabelText("Price per person");
    await user.clear(price);
    expect(dialog.queryByText(/at the lower price/)).not.toBeInTheDocument();
    await user.type(price, "70");
    expect(dialog.queryByText(/at the lower price/)).not.toBeInTheDocument();
    await user.clear(price);
    await user.type(price, "60");
    expect(dialog.getByText(/may cancel and book again at the lower price/)).toBeInTheDocument();
    await user.click(dialog.getByRole("button", { name: "Save price" }));
    await waitFor(() => expect(section).toHaveTextContent("$60 per person"));
    expect(sent).toEqual([{ price_per_person: "60" }]);
  });

  it("doesn't warn when nobody has a place at the tour's price", async () => {
    serveTour({ status: "published" });
    serveDates(
      makeOwnDate({ reserved_capacity: 0 }),
      makeOwnDate({ id: "own", price_per_person: "99.00" }),
      makeOwnDate({ id: "past", starts_at: "2020-01-01T07:00:00Z" }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Change price" }));
    const dialog = within(await screen.findByRole("dialog"));
    const price = dialog.getByLabelText("Price per person");
    await user.clear(price);
    await user.type(price, "60");
    await waitFor(() => expect(dialog.queryByText(/at the lower price/)).not.toBeInTheDocument());
  });

  it("changes the policy of a live tour, after showing what it says", async () => {
    const state = serveTour({ status: "published" });
    const chosen: unknown[] = [];
    server.use(
      http.put(`${TOUR_API}/cancellation-policy`, async ({ request }) => {
        chosen.push(await request.json());
        state.tour = { ...state.tour, cancellation_terms: MODERATE };
        return HttpResponse.json(state.tour);
      }),
    );
    const { user } = renderApp(PATH);
    const section = await screen.findByRole("region", { name: "Cancellation" });
    const select = within(section).getByLabelText("Cancellation policy");
    const use = within(section).getByRole("button", { name: "Use this policy" });
    expect(select).toHaveDisplayValue("Flexible");
    expect(use).toBeDisabled();
    await within(section).findByRole("option", { name: "Moderate" });
    await user.selectOptions(select, "Moderate");
    expect(section).toHaveTextContent("After that, up to 24 hours before the start50%");
    expect(section).toHaveTextContent('Not saved yet. The tour still has "Flexible".');
    await user.click(use);
    expect(await within(section).findByRole("status")).toHaveTextContent(
      'New bookings get "Moderate" from now on.',
    );
    expect(chosen).toEqual([{ policy_id: MODERATE.policy_id }]);
    expect(select).toHaveDisplayValue("Moderate");
    expect(use).toBeDisabled();
  });

  it("keeps what is typed in the form when the policy is changed", async () => {
    const state = serveTour();
    server.use(
      http.put(`${TOUR_API}/cancellation-policy`, () => {
        state.tour = { ...state.tour, cancellation_terms: MODERATE };
        return HttpResponse.json(state.tour);
      }),
    );
    const { user } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Name of the tour"), "!");
    await screen.findByRole("option", { name: "Moderate" });
    await user.selectOptions(screen.getByLabelText("Cancellation policy"), "Moderate");
    await user.click(screen.getByRole("button", { name: "Use this policy" }));
    await screen.findByText(/New bookings get "Moderate"/);
    expect(screen.getByLabelText("Name of the tour")).toHaveValue("Valley of the Kings!");
    expect(screen.getByText("You have unsaved changes.")).toBeInTheDocument();
  });

  it("explains a policy that isn't offered any more, and keeps one the tour already has", async () => {
    serveTour({ cancellation_terms: { ...FLEXIBLE, policy_id: "old", name: "Old rules" } });
    server.use(
      http.put(`${TOUR_API}/cancellation-policy`, () =>
        apiError(409, "CANCELLATION_POLICY_INACTIVE"),
      ),
    );
    const { user } = renderApp(PATH);
    const select = await screen.findByLabelText("Cancellation policy");
    expect(select).toHaveDisplayValue("Old rules");
    await within(select).findByRole("option", { name: "Moderate" });
    expect(select).toHaveDisplayValue("Old rules");
    await user.selectOptions(select, "Moderate");
    await user.click(screen.getByRole("button", { name: "Use this policy" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("can't be chosen any more");
  });

  it.each(["pending_review", "hidden", "archived"] as const)(
    "only shows the policy of a tour that is %s",
    async (status) => {
      serveTour({ status });
      renderApp(PATH);
      const section = await screen.findByRole("region", { name: "Cancellation" });
      expect(section).toHaveTextContent("Flexible. Free cancellation");
      expect(within(section).queryByRole("combobox")).not.toBeInTheDocument();
    },
  );

  it("shows why a tour was sent back", async () => {
    serveTour({ status: "rejected", rejection_reason: "The photos are too dark." });
    renderApp(PATH);
    expect(await screen.findByText("The photos are too dark.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeEnabled();
  });

  it("locks a live tour until it is taken offline", async () => {
    const state = serveTour({ status: "published" });
    server.use(
      http.post(`${TOUR_API}/unpublish`, () => {
        state.tour = { ...state.tour, status: "unpublished" };
        return HttpResponse.json(state.tour);
      }),
    );
    const { user } = renderApp(PATH);
    expect(await screen.findByText(/take it offline first/)).toBeInTheDocument();
    expect(screen.queryByLabelText("Name of the tour")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add photos" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Take offline" }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent("until our team has approved it again");
    await user.click(within(dialog).getByRole("button", { name: "Take offline" }));
    expect(await screen.findByLabelText("Name of the tour")).toBeInTheDocument();
  });

  it("deletes a draft without asking about unsaved changes", async () => {
    serveTour();
    let deleted = false;
    server.use(
      http.delete(TOUR_API, () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const { user, router } = renderApp(PATH);
    await user.type(await screen.findByLabelText("Name of the tour"), "!");
    await user.click(screen.getByRole("button", { name: "Delete draft" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete draft" }),
    );
    expect(await screen.findByRole("heading", { name: "No tours yet" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/provider/tours");
    expect(deleted).toBe(true);
  });
});

describe("Photos", () => {
  const file = (name: string) => new File(["x"], name, { type: "image/jpeg" });

  /** Adding an uploaded photo to the tour, as the API does. */
  function serveAdding(state: { tour: Tour }, answer?: (count: number) => Response | undefined) {
    const added: string[] = [];
    server.use(
      http.post(`${TOUR_API}/images`, async ({ request }) => {
        const { media_id } = (await request.json()) as { media_id: string };
        added.push(media_id);
        const refused = answer?.(added.length);
        if (refused) return refused;
        const photo = { ...makePhoto(`new-${added.length}`), media_id };
        state.tour = { ...state.tour, images: [...state.tour.images, photo] };
        return HttpResponse.json(photo, { status: 201 });
      }),
    );
    return added;
  }

  it("uploads photos with a bar each, and explains the ones that don't work", async () => {
    const state = serveTour({ images: [] });
    const media = serveMedia({ failing: ["two.jpg"] });
    server.use(...media.handlers);
    const added = serveAdding(state);
    const { user } = renderApp(PATH);
    await user.upload(await screen.findByLabelText("Photo files"), [
      file("one.jpg"),
      file("two.jpg"),
      file("three.jpg"),
    ]);
    expect(await screen.findByText("2 photos added.")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("1 photo was not added");
    expect(screen.getByRole("alert")).toHaveTextContent(
      "two.jpg: This isn't a JPEG, PNG or WebP photo the server can read.",
    );
    expect(screen.getByText("Cover")).toBeInTheDocument();
    expect(media.state.sent).toHaveLength(3);
    // In the order they were chosen, whichever finished first.
    expect(added).toEqual(["media-1", "media-3"]);
  });

  it("shows each photo's progress, and waits before the tour can be sent or left", async () => {
    const state = serveTour();
    server.use(...serveMedia({ processing: true }).handlers);
    let finish = () => {};
    const sent = new Promise<void>((resolve) => (finish = resolve));
    serveAdding(state);
    server.use(
      http.post(`${TOUR_API}/images`, async () => {
        await sent;
        return HttpResponse.json(makePhoto("new"), { status: 201 });
      }),
    );
    const { user } = renderApp(PATH);
    await user.upload(await screen.findByLabelText("Photo files"), [file("one.jpg")]);
    expect(await screen.findByText("Your photos are still being sent.")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: /^one\.jpg/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeDisabled();
    await user.click(within(screen.getByRole("main")).getByRole("link", { name: "My tours" }));
    await user.click(await screen.findByRole("button", { name: "Stay here" }));
    finish();
    expect(await screen.findByText("1 photo added.")).toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeEnabled();
  });

  it("stops at the limit, and can send the rest later", async () => {
    const state = serveTour({ images: [] });
    server.use(...serveMedia().handlers);
    let full = true;
    const added = serveAdding(state, (count) =>
      full && count > 1 ? apiError(409, "TOO_MANY_IMAGES", { limit: 10 }) : undefined,
    );
    const { user } = renderApp(PATH);
    await user.upload(await screen.findByLabelText("Photo files"), [
      file("one.jpg"),
      file("two.jpg"),
      file("three.jpg"),
    ]);
    expect(await screen.findByText("2 photos were not added")).toBeInTheDocument();
    expect(added).toHaveLength(2);
    full = false;
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("2 photos added.")).toBeInTheDocument();
    expect(screen.queryByText(/not added/)).not.toBeInTheDocument();
  });

  it("changes the order, and puts it back when that fails", async () => {
    const state = serveTour({ images: ["a", "b", "c"].map(makePhoto) });
    const orders: unknown[] = [];
    let works = true;
    server.use(
      http.patch(`${TOUR_API}/images/order`, async ({ request }) => {
        const { image_ids } = (await request.json()) as { image_ids: string[] };
        orders.push(image_ids);
        if (!works) return HttpResponse.error();
        state.tour = { ...state.tour, images: image_ids.map(makePhoto) };
        return HttpResponse.json(state.tour.images);
      }),
    );
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Make photo 3 the cover" }));
    await waitFor(() => expect(orders).toEqual([["c", "a", "b"]]));
    const sources = () =>
      within(screen.getByRole("region", { name: "Photos" }))
        .getAllByRole("img")
        .map((image) => image.getAttribute("src")?.at(-5));
    await waitFor(() => expect(sources()).toEqual(["c", "a", "b"]));

    works = false;
    await user.click(screen.getByRole("button", { name: "Move photo 1 later" }));
    expect(await screen.findByText(/The order was not saved/)).toBeInTheDocument();
    await waitFor(() => expect(sources()).toEqual(["c", "a", "b"]));
  });

  it("removes a photo after asking", async () => {
    serveTour({ images: [makePhoto("a")] });
    server.use(http.delete(`${TOUR_API}/images/a`, () => new HttpResponse(null, { status: 204 })));
    const { user } = renderApp(PATH);
    await user.click(await screen.findByRole("button", { name: "Remove photo 1" }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Remove photo" }),
    );
    expect(await screen.findByText(/No photos yet/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send for review" })).toBeDisabled();
  });
});
