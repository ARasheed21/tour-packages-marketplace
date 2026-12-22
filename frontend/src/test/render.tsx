import { QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";

import { AnalyticsProvider } from "@/analytics/AnalyticsProvider";
import type { Analytics } from "@/analytics/core";
import { createQueryClient } from "@/app/queryClient";
import { routes } from "@/app/router";
import { AuthProvider } from "@/auth/AuthProvider";

/**
 * Renders the whole app at a path, with the real routes, guards and session handling. Nothing is
 * counted, unless a test brings something to count with.
 */
export function renderApp(path = "/", { analytics }: { analytics?: Analytics } = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const queryClient = createQueryClient();
  const user = userEvent.setup();
  const pages = <RouterProvider router={router} />;
  const view = render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        {analytics ? <AnalyticsProvider analytics={analytics}>{pages}</AnalyticsProvider> : pages}
      </AuthProvider>
    </QueryClientProvider>,
  );
  return { ...view, router, user, queryClient };
}
