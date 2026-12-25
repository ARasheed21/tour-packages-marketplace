import { type Query, QueryClient } from "@tanstack/react-query";

import { isTemporary, WAKE_UP_WAITS_MS } from "@/api/errors";
import { onOldAnswer } from "@/api/old-answers";

/** Queries that answer the same to everybody. All others belong to the person who is signed in. */
const PUBLIC_DATA: readonly unknown[] = ["tours", "catalog"];

export function isPublicData({ queryKey }: Pick<Query, "queryKey">): boolean {
  return PUBLIC_DATA.includes(queryKey[0]);
}

/** Together longer than the server needs to wake up. */
const ASK_AGAIN_MS = [2_000, 5_000, 10_000, 20_000];

/** Shows the new data in place of the edge's old copy, as soon as the API has given it. */
function replaceOldAnswers(client: QueryClient): void {
  let tries = 0;
  let waiting = false;
  const askAgain = async () => {
    waiting = false;
    tries++;
    await client.invalidateQueries({ predicate: isPublicData }, { cancelRefetch: false });
    if (!isWaiting()) tries = 0; // All new, or the API is down. The next page may try again.
  };
  const isWaiting = () => waiting; // it can change while the queries are asked again
  onOldAnswer(() => {
    if (waiting || tries >= ASK_AGAIN_MS.length) return;
    waiting = true;
    setTimeout(() => void askAgain(), ASK_AGAIN_MS[tries]);
  });
}

function shouldRetry(failureCount: number, error: unknown): boolean {
  return failureCount < WAKE_UP_WAITS_MS.length && isTemporary(error);
}

export function createQueryClient(): QueryClient {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: shouldRetry,
        retryDelay: (failureCount) => WAKE_UP_WAITS_MS[failureCount] ?? 8000,
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  });
  replaceOldAnswers(client);
  return client;
}
