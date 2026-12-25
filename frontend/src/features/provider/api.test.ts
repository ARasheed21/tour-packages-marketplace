import { createQueryClient } from "@/app/queryClient";
import { makeProviderBooking, makeSuggestions, TOUR_ID } from "@/test/provider";

import { keepProviderBooking, suggestionsQuery } from "./api";

it("asks for new price suggestions after a booking was answered", () => {
  const client = createQueryClient();
  const { queryKey } = suggestionsQuery(TOUR_ID);
  client.setQueryData(queryKey, makeSuggestions(null));
  expect(client.getQueryState(queryKey)?.isInvalidated).toBe(false);
  keepProviderBooking(client, makeProviderBooking());
  expect(client.getQueryState(queryKey)?.isInvalidated).toBe(true);
});
