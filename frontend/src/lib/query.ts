import type { QueryClient, QueryKey } from "@tanstack/react-query";

/**
 * Before putting an answer of the API into the cache: an older request that is still on its way
 * would bring back how things were.
 */
export function stopLoading(queryClient: QueryClient, queryKey: QueryKey): void {
  void queryClient.cancelQueries({ queryKey, exact: true });
}
