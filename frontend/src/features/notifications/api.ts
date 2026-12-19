import {
  keepPreviousData,
  queryOptions,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";
import { useAuth } from "@/auth/AuthContext";
import { safeNext } from "@/auth/roles";

type Schemas = components["schemas"];
export type Notification = Schemas["NotificationOut"];
export type Preference = Schemas["PreferenceOut"];
export type Category = Schemas["Category"];

export const INBOX = "/notifications";
export const SETTINGS = "/notifications/settings";

const PER_PAGE = 20;
const POLL_MS = 60_000;

/** How many notifications are unread. Asks every minute while the tab is in front. */
export function useUnreadCount() {
  const { user } = useAuth();
  return useQuery({
    queryKey: ["notifications", "count"],
    queryFn: async ({ signal }) =>
      (await unwrap(api.GET("/api/v1/notifications/unread-count", { signal }))).count,
    enabled: user !== null,
    refetchInterval: POLL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });
}

/** The inbox, newest first. Something can arrive at any time, so every look at it asks again. */
export function useNotifications({ unread }: { unread: boolean }) {
  return useInfiniteQuery({
    queryKey: ["notifications", "list", { unread }],
    queryFn: ({ pageParam, signal }) =>
      unwrap(
        api.GET("/api/v1/notifications", {
          params: {
            query: { unread, limit: PER_PAGE, ...(pageParam ? { cursor: pageParam } : {}) },
          },
          signal,
        }),
      ),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
}

/** Loads the count and the lists again, also after a failure: it may have worked all the same. */
function useReload() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: ["notifications"] });
}

export function useMarkRead() {
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(
        api.POST("/api/v1/notifications/{notification_id}/read", {
          params: { path: { notification_id: id } },
        }),
      ),
    onSettled: useReload(),
  });
}

export function useMarkAllRead() {
  return useMutation({
    mutationFn: () => unwrap(api.POST("/api/v1/notifications/read-all")),
    onSettled: useReload(),
  });
}

/** Which kinds also come by email. Not under "notifications", which is reloaded all the time. */
export const preferencesQuery = queryOptions({
  queryKey: ["notification-preferences"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/me/notification-preferences", { signal })),
});

/** Changes only the kinds that are given. */
export function savePreferences(items: Schemas["PreferenceIn"][]) {
  return unwrap(api.PUT("/api/v1/me/notification-preferences", { body: { items } }));
}

/** Where a notification leads on this site, or null, such as for an announcement. */
export function linkOf({ link }: Notification): string | null {
  return safeNext(link);
}
