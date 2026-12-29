import { screen } from "@testing-library/react";

import { createAnalytics, OPT_OUT_KEY } from "@/analytics/core";
import { makeAnalytics } from "@/test/analytics";
import { renderApp } from "@/test/render";

afterEach(() => localStorage.clear());

it("says what happens to a typed search", async () => {
  renderApp("/privacy");
  await screen.findByRole("heading", { name: "Searching" });
  expect(screen.getByText(/Cloudflare/)).toHaveTextContent(/30 days, without your name or account/);
  expect(screen.queryByText(/The words you search for are not kept/)).toBeNull();
});

it("names who watches our servers, and what they don't get", async () => {
  renderApp("/privacy");
  await screen.findByRole("heading", { name: "When something breaks" });
  expect(screen.getByText(/Grafana Labs/)).toHaveTextContent(/leave out names, email addresses/);
});

describe("the switch for counting visits", () => {
  it("turns counting off in this browser, and on again", async () => {
    const analytics = createAnalytics({ endpoint: "/collect" });
    const { user, unmount } = renderApp("/privacy", { analytics });
    const counting = await screen.findByRole("switch", { name: "Count my visits" });
    expect(counting).toBeChecked();
    await user.click(counting);
    expect(counting).not.toBeChecked();
    expect(counting).toHaveAccessibleDescription(/Nothing is counted in this browser/);
    expect(localStorage.getItem(OPT_OUT_KEY)).toBe("1");
    unmount();

    renderApp("/privacy", { analytics });
    const again = await screen.findByRole("switch", { name: "Count my visits" });
    expect(again).not.toBeChecked();
    await user.click(again);
    expect(again).toBeChecked();
    expect(localStorage).toHaveLength(0);
  });

  it("says so when the browser already refuses", async () => {
    const { analytics } = makeAnalytics({ refusedByBrowser: () => true });
    renderApp("/privacy", { analytics });
    const counting = await screen.findByRole("switch", { name: "Count my visits" });
    expect(counting).toBeDisabled();
    expect(counting).not.toBeChecked();
    expect(counting).toHaveAccessibleDescription(/Global Privacy Control/);
  });
});
