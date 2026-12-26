import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useSearchParams } from "react-router";

import { FilterTabs } from "./filter-tabs";

function Filters() {
  const state = useSearchParams()[0].get("state") ?? "all";
  const link = (text: string) => ({
    to: `?state=${text.toLowerCase()}`,
    text,
    current: state === text.toLowerCase(),
  });
  return (
    <FilterTabs
      label="Filter tours"
      links={["All", "Live"].map(link)}
      more={["Offline", "Archived"].map(link)}
    />
  );
}

it("keeps the rare states in a menu, and names the chosen one", async () => {
  const user = userEvent.setup();
  render(
    <MemoryRouter>
      <Filters />
    </MemoryRouter>,
  );
  const tabs = within(screen.getByRole("navigation", { name: "Filter tours" }));
  expect(tabs.getByRole("link", { current: "page" })).toHaveTextContent("All");
  await user.click(tabs.getByRole("button", { name: "More states" }));
  await user.click(screen.getByRole("menuitem", { name: "Archived" }));

  const chosen = await tabs.findByRole("button", { name: /^Chosen state: ?Archived$/ });
  await waitFor(() => expect(screen.queryByRole("menu")).not.toBeInTheDocument());
  expect(tabs.queryByRole("link", { current: "page" })).not.toBeInTheDocument();
  await user.click(chosen);
  expect(screen.getByRole("menuitem", { current: "page" })).toHaveTextContent("Archived");
  await user.keyboard("{Escape}");
  await user.click(tabs.getByRole("link", { name: "Live" }));
  expect(tabs.getByRole("button", { name: "More states" })).toBeInTheDocument();
});
