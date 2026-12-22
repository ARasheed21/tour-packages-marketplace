import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { asAdmin } from "@/test/admin";
import { FLEXIBLE_POLICY, MODERATE_POLICY } from "@/test/cancellation";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

type Policy = typeof FLEXIBLE_POLICY;
const URL = `${API}/admin/cancellation-policies`;

function serve(list: Policy[] = [FLEXIBLE_POLICY, MODERATE_POLICY]) {
  const state = { list, sent: [] as Record<string, unknown>[] };
  server.use(
    http.get(URL, () => HttpResponse.json(state.list)),
    http.post(URL, async ({ request }) => {
      const body = (await request.json()) as Policy;
      state.sent.push(body);
      if (body.name === "Flexible") return apiError(409, "NAME_TAKEN");
      const made = { ...body, id: "new", is_active: true, is_default: false };
      state.list = [...state.list, made];
      return HttpResponse.json(made, { status: 201 });
    }),
    http.patch(`${URL}/:id`, async ({ request, params }) => {
      const body = (await request.json()) as Partial<Policy>;
      state.sent.push(body);
      state.list = state.list.map((policy) => ({
        ...policy,
        ...(body.is_default ? { is_default: false } : {}),
        ...(policy.id === params.id ? body : {}),
      }));
      return HttpResponse.json(state.list.find(({ id }) => id === params.id));
    }),
  );
  return state;
}

const card = async (name: string) => {
  const heading = await screen.findByRole("heading", { name });
  return heading.closest("article") as HTMLElement;
};

describe("Cancellation policies", () => {
  beforeEach(() => server.use(...asAdmin));

  it("shows each policy as travelers read it, and which one new tours get", async () => {
    serve();
    renderApp("/admin/cancellation-policies");
    const flexible = await card("Flexible");
    expect(flexible).toHaveTextContent("New tours get it");
    expect(flexible).toHaveTextContent("Up to 24 hours before the startFree");
    // The default can't be switched off, so that isn't offered.
    expect(within(flexible).queryByRole("button", { name: /Stop using/ })).toBeNull();
    expect(await card("Moderate")).toHaveTextContent(
      "After that, up to 24 hours before the start50%",
    );
  });

  it("adds a policy, with a preview and an explanation of what doesn't fit", async () => {
    const state = serve();
    const { user } = renderApp("/admin/cancellation-policies");
    await user.click(await screen.findByRole("button", { name: "Add a policy" }));
    const dialog = within(await screen.findByRole("dialog"));
    const preview = dialog.getByRole("region", { name: "Preview" });
    const add = dialog.getByRole("button", { name: "Add policy" });
    const period = (number: number) =>
      within(dialog.getByRole("group", { name: `Period ${number}` }));
    expect(preview).toHaveTextContent("Up to 24 hours before the startFree");

    await user.type(dialog.getByLabelText("Name"), "Flexible");
    await user.type(dialog.getByLabelText("Description"), "Free for a week.");
    await user.click(dialog.getByRole("button", { name: "Add a period" }));
    expect(preview).toHaveTextContent("The table shows here once");
    await user.type(period(2).getByLabelText("Until, hours before"), "168");
    await user.type(period(2).getByLabelText("Penalty, %"), "30");
    await user.click(add);
    // Period 2 comes first in time, so period 1 must not be cheaper.
    expect(
      await dialog.findByText("The penalty can't get smaller as the start gets closer."),
    ).toBeInTheDocument();
    expect(period(1).getByLabelText("Penalty, %")).toBeInvalid();
    expect(state.sent).toEqual([]);

    await user.clear(period(1).getByLabelText("Penalty, %"));
    await user.type(period(1).getByLabelText("Penalty, %"), "50");
    expect(preview).toHaveTextContent("Up to 7 days before the start30%");
    expect(preview).toHaveTextContent("After that, up to 24 hours before the start50%");
    await user.click(add);
    expect(await dialog.findByText("There is already one with this name.")).toBeInTheDocument();
    await user.type(dialog.getByLabelText("Name"), " week");
    await user.click(add);
    expect(await card("Flexible week")).toHaveTextContent("Free for a week.");
    expect(state.sent.at(-1)).toEqual({
      name: "Flexible week",
      description: "Free for a week.",
      rules: [
        { min_hours_before: 168, penalty_percent: 30 },
        { min_hours_before: 24, penalty_percent: 50 },
        { min_hours_before: 0, penalty_percent: 100 },
      ],
    });
  });

  it("takes at most five periods, and one is enough", async () => {
    const state = serve();
    const { user } = renderApp("/admin/cancellation-policies");
    await user.click(await screen.findByRole("button", { name: "Add a policy" }));
    const dialog = within(await screen.findByRole("dialog"));
    for (let count = 0; count < 3; count++)
      await user.click(dialog.getByRole("button", { name: "Add a period" }));
    expect(dialog.queryByRole("button", { name: "Add a period" })).toBeNull();
    for (let count = 4; count > 0; count--)
      await user.click(dialog.getByRole("button", { name: `Remove period ${count}` }));
    await user.type(dialog.getByLabelText("Name"), "Never free");
    await user.type(dialog.getByLabelText("Description"), "No refund.");
    await user.click(dialog.getByRole("button", { name: "Add policy" }));
    expect(await card("Never free")).toHaveTextContent("Until the start100%");
    expect(state.sent.at(-1)?.rules).toEqual([{ min_hours_before: 0, penalty_percent: 100 }]);
  });

  it("corrects the words, and sends only what changed", async () => {
    const state = serve();
    const { user } = renderApp("/admin/cancellation-policies");
    await user.click(await screen.findByRole("button", { name: "Edit text of Moderate" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.queryByLabelText(/Penalty/)).toBeNull();
    await user.type(dialog.getByLabelText("Description"), " Then half.");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(async () =>
      expect(await card("Moderate")).toHaveTextContent("Free until a week before. Then half."),
    );
    expect(state.sent).toEqual([{ description: "Free until a week before. Then half." }]);
  });

  it("moves the default, and takes a policy out of use and back", async () => {
    const state = serve();
    const { user } = renderApp("/admin/cancellation-policies");
    await user.click(await screen.findByRole("button", { name: "Make default: Moderate" }));
    await user.click(await screen.findByRole("button", { name: "Make default" }));
    await waitFor(async () => expect(await card("Moderate")).toHaveTextContent("New tours get it"));
    await user.click(await screen.findByRole("button", { name: "Stop using Flexible" }));
    await user.click(await screen.findByRole("button", { name: "Stop using it" }));
    await waitFor(async () => expect(await card("Flexible")).toHaveTextContent("Not in use"));
    expect(screen.queryByRole("button", { name: "Make default: Flexible" })).toBeNull();
    await user.click(screen.getByRole("button", { name: "Use again: Flexible" }));
    await user.click(await screen.findByRole("button", { name: "Use it again" }));
    await waitFor(async () => expect(await card("Flexible")).not.toHaveTextContent("Not in use"));
    expect(state.sent).toEqual([{ is_default: true }, { is_active: false }, { is_active: true }]);
  });

  it("explains why another admin's new default can't be switched off", async () => {
    serve();
    server.use(http.patch(`${URL}/:id`, () => apiError(409, "CANCELLATION_POLICY_INACTIVE")));
    const { user } = renderApp("/admin/cancellation-policies");
    await user.click(await screen.findByRole("button", { name: "Stop using Moderate" }));
    await user.click(await screen.findByRole("button", { name: "Stop using it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("it has to stay in use");
  });
});
