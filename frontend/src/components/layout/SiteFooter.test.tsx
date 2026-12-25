import { screen, waitFor, within } from "@testing-library/react";

import { makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

const footer = () => within(screen.getByRole("contentinfo"));
const names = () =>
  footer()
    .getAllByRole("link")
    .map((link) => link.textContent);

describe("The footer", () => {
  it("offers a visitor the ways in", async () => {
    renderApp("/");
    expect(await footer().findByRole("link", { name: "Log in" })).toHaveAttribute("href", "/login");
    expect(names()).toEqual(
      expect.arrayContaining(["Browse tours", "Create an account", "List your tours", "Privacy"]),
    );
    expect(names()).not.toContain("My profile");
  });

  it.each([
    ["traveler", "My bookings", "/account/bookings"],
    ["provider", "My tours", "/provider/tours"],
    ["admin", "Manage tours", "/admin/tours"],
  ] as const)("offers a signed-in %s their own pages", async (role, name, path) => {
    server.use(...signedInAs(makeUser({ role })));
    renderApp("/");
    expect(await footer().findByRole("link", { name })).toHaveAttribute("href", path);
    expect(names()).toEqual(expect.arrayContaining(["Browse tours", "My profile", "Privacy"]));
    for (const gone of ["Log in", "Create an account", "Forgot password", "List your tours"])
      expect(names()).not.toContain(gone);
  });

  it("promises nothing while it is not known who is there", async () => {
    server.use(...signedInAs(makeUser()));
    renderApp("/");
    expect(names()).not.toContain("Log in");
    await waitFor(() => expect(names()).toContain("My bookings"));
  });
});
