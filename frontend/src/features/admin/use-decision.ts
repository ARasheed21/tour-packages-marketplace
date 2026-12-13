import { useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { forgetAll } from "./api";

/** What every decision window does when things moved on, and where the keyboard goes after it. */
export function useDecision() {
  const queryClient = useQueryClient();
  const status = useRef<HTMLDivElement>(null);
  return {
    queryClient,
    /** Goes on the text about the state, which takes the focus once the button is gone. */
    status,
    dialog: {
      onRefused: () => forgetAll(queryClient),
      onClosed: () => status.current?.focus(),
    },
  };
}
