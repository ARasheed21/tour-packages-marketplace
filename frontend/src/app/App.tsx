import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { RouterProvider } from "react-router";

import { AnalyticsProvider } from "@/analytics/AnalyticsProvider";
import { siteAnalytics } from "@/analytics/site";
import { AuthProvider } from "@/auth/AuthProvider";

import { createQueryClient } from "./queryClient";
import { createAppRouter } from "./router";

export function App() {
  const [queryClient] = useState(createQueryClient);
  const [router] = useState(createAppRouter);
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <AnalyticsProvider analytics={siteAnalytics}>
          <RouterProvider router={router} />
        </AnalyticsProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
