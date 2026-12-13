import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import type { Category, Destination } from "../api";
import { asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const CULTURE: Category = {
  id: "c1",
  name: "Culture",
  slug: "culture",
  description: "Temples and tombs.",
  status: "active",
};
const LUXOR: Destination = {
  id: "d1",
  name: "Luxor",
  slug: "luxor",
  country_code: "EG",
  description: null,
  status: "inactive",
};

describe("Categories and destinations", () => {
  beforeEach(() => server.use(...asAdmin));

  it("adds a category, and says which field is wrong", async () => {
    const list = [CULTURE];
    const sent: unknown[] = [];
    server.use(
      http.get(`${API}/admin/categories`, () => HttpResponse.json(list)),
      http.post(`${API}/admin/categories`, async ({ request }) => {
        const body = (await request.json()) as { name: string };
        sent.push(body);
        if (body.name === "Culture") return apiError(409, "NAME_TAKEN");
        const made: Category = { ...CULTURE, id: "c2", name: body.name, slug: "desert" };
        list.push(made);
        return HttpResponse.json(made, { status: 201 });
      }),
    );
    const { user } = renderApp("/admin/categories");
    await user.click(await screen.findByRole("button", { name: "Add a category" }));
    const dialog = within(await screen.findByRole("dialog"));
    await user.click(dialog.getByRole("button", { name: "Add category" }));
    expect(await dialog.findByText("Enter a name.")).toBeInTheDocument();

    await user.type(dialog.getByLabelText("Name"), "Culture");
    await user.click(dialog.getByRole("button", { name: "Add category" }));
    expect(await dialog.findByText("There is already one with this name.")).toBeInTheDocument();
    expect(dialog.getByLabelText("Name")).toBeInvalid();

    await user.clear(dialog.getByLabelText("Name"));
    await user.type(dialog.getByLabelText("Name"), "Desert");
    await user.click(dialog.getByRole("button", { name: "Add category" }));
    expect(await screen.findByRole("heading", { name: "Desert" })).toBeInTheDocument();
    expect(sent.at(-1)).toEqual({ name: "Desert", slug: null, description: null });
  });

  it("sends only what changed in a destination", async () => {
    const sent: unknown[] = [];
    server.use(
      http.get(`${API}/admin/destinations`, () => HttpResponse.json([LUXOR])),
      http.patch(`${API}/admin/destinations/d1`, async ({ request }) => {
        sent.push(await request.json());
        return HttpResponse.json({ ...LUXOR, country_code: "JO" });
      }),
    );
    const { user } = renderApp("/admin/destinations");
    await user.click(await screen.findByRole("button", { name: "Edit Luxor, Egypt" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByLabelText("Country")).toHaveDisplayValue("Egypt");
    await user.selectOptions(dialog.getByLabelText("Country"), "Jordan");
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(sent).toEqual([{ country_code: "JO" }]);
    expect(screen.getByRole("button", { name: "Edit Luxor, Egypt" })).toHaveFocus();
  });

  it("takes a category out of use and back", async () => {
    let culture = CULTURE;
    server.use(
      http.get(`${API}/admin/categories`, () => HttpResponse.json([culture])),
      http.patch(`${API}/admin/categories/c1`, async ({ request }) => {
        culture = { ...culture, ...((await request.json()) as Partial<Category>) };
        return HttpResponse.json(culture);
      }),
    );
    const { user } = renderApp("/admin/categories");
    await user.click(await screen.findByRole("button", { name: "Stop using Culture" }));
    await user.click(await screen.findByRole("button", { name: "Stop using it" }));
    expect(await screen.findByText("Not in use")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use Culture again" }));
    await user.click(await screen.findByRole("button", { name: "Use it again" }));
    expect(await screen.findByText("In use")).toBeInTheDocument();
  });

  it("puts a taken web address next to its field", async () => {
    server.use(
      http.get(`${API}/admin/categories`, () => HttpResponse.json([CULTURE])),
      http.patch(`${API}/admin/categories/c1`, () => apiError(409, "SLUG_TAKEN")),
    );
    const { user } = renderApp("/admin/categories");
    await user.click(await screen.findByRole("button", { name: "Edit Culture" }));
    const slug = await screen.findByLabelText("Web address");
    await user.clear(slug);
    await user.type(slug, "desert");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText(/This web address is taken/)).toBeInTheDocument();
    expect(slug).toBeInvalid();
    expect(slug).toHaveFocus();
  });
});
