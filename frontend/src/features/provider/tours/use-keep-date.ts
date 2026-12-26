import { useQueryClient } from "@tanstack/react-query";

import { stopLoading } from "@/lib/query";

import { forgetTourLists, type OwnDate, ownDatesQuery, ownTourQuery } from "../api";

/** Puts a new or changed date on the page at once. */
export function useKeepDate() {
  const queryClient = useQueryClient();
  return (changed: OwnDate) => {
    stopLoading(queryClient, ownDatesQuery(changed.tour_id).queryKey);
    queryClient.setQueryData(ownDatesQuery(changed.tour_id).queryKey, (old) =>
      old
        ? [...old.filter(({ id }) => id !== changed.id), changed].sort((a, b) =>
            a.starts_at.localeCompare(b.starts_at),
          )
        : old,
    );
    // The lowest price of the tour can be another one now.
    void queryClient.invalidateQueries({ queryKey: ownTourQuery(changed.tour_id).queryKey });
    forgetTourLists(queryClient);
  };
}
