import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { tourFeatures } from "@/test/features";
import { server } from "@/test/server";

import { NO_FILTERS, type TourFilters } from "../search";
import { FilterPanel } from "./FilterPanel";

it("keeps ticks while the page's address hasn't followed yet, and then follows it", async () => {
  server.use(tourFeatures);
  const changes: Partial<TourFilters>[] = [];
  const queryClient = new QueryClient();
  const panel = (filters: TourFilters) => (
    <QueryClientProvider client={queryClient}>
      <FilterPanel filters={filters} onChange={(patch) => changes.push(patch)} />
    </QueryClientProvider>
  );
  const user = userEvent.setup();
  const { rerender } = render(panel(NO_FILTERS));
  const later = await screen.findByRole("checkbox", { name: "Private tour" });
  const first = screen.getByRole("checkbox", { name: "Hotel pickup" });
  await user.click(later);
  expect(later).toBeChecked();
  await user.click(first);
  expect(changes).toEqual([
    { features: ["private_tour"] },
    { features: ["hotel_pickup", "private_tour"] },
  ]);
  // A removed chip, or the back button.
  rerender(panel({ ...NO_FILTERS, features: ["hotel_pickup", "private_tour"] }));
  rerender(panel({ ...NO_FILTERS, features: ["hotel_pickup"] }));
  expect(first).toBeChecked();
  expect(later).not.toBeChecked();
});
