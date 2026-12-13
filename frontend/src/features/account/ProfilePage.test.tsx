import { screen } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { API, makeUser, signedInAs } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

describe("My profile", () => {
  it("shows the account and saves a new name and phone", async () => {
    const me = makeUser();
    let sent: unknown;
    server.use(
      ...signedInAs(me),
      http.patch(`${API}/me`, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ ...me, name: "Mona H.", phone: "+20 100 000 0000" });
      }),
    );
    const { user } = renderApp("/account/profile");

    const name = await screen.findByLabelText("Full name");
    expect(screen.getByText("mona@example.com")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled();

    await user.clear(name);
    await user.type(name, "Mona H.");
    await user.type(screen.getByLabelText(/Phone/), "+20 100 000 0000");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Your profile is saved.")).toBeInTheDocument();
    expect(sent).toEqual({ name: "Mona H.", phone: "+20 100 000 0000" });
    expect(screen.getByRole("button", { name: "Account menu for Mona H." })).toBeInTheDocument();
  });
});
