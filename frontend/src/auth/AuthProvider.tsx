import { useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useEffect, useMemo, useState } from "react";

import { AuthContext, type AuthState, type AuthStatus } from "./AuthContext";
import { onSessionChange, refreshSession, restoreSession, type User } from "./session";

const CHANNEL = "tpm-auth";

/**
 * Restores the session from the refresh cookie on start, and keeps every tab in step: when one
 * tab signs out or in, the others follow.
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(CHANNEL);
    let previousId: string | null | undefined;

    const unsubscribe = onSessionChange((next) => {
      setUser(next);
      setStatus(next ? "signedIn" : "signedOut");
      const nextId = next?.id ?? null;
      if (previousId !== undefined && previousId !== nextId) {
        // Another person's data must never stay on screen.
        queryClient.clear();
        channel?.postMessage(nextId);
      }
      previousId = nextId;
    });

    if (channel) {
      channel.onmessage = (event: MessageEvent<string | null>) => {
        if (event.data === previousId) return;
        void refreshSession().catch(() => undefined);
      };
    }

    restoreSession().catch(() => {
      // The API could not be reached. Pages still work for visitors; protected pages ask to log in.
      setStatus("signedOut");
    });

    return () => {
      unsubscribe();
      channel?.close();
    };
  }, [queryClient]);

  const value = useMemo<AuthState>(() => ({ status, user, setUser }), [status, user]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
