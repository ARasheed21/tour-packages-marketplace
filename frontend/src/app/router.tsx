import { createBrowserRouter, Outlet, type RouteObject } from "react-router";

import { RedirectIfSignedIn, RequireAuth } from "@/auth/RequireAuth";
import { AppLayout } from "@/components/layout/AppLayout";
import { SiteFrame } from "@/components/layout/SiteFrame";
import { PageSpinner } from "@/components/ui/spinner";
import { nameThePage } from "@/lib/crash-reports";
import { HomePage } from "@/pages/HomePage";
import { RouteError } from "@/pages/RouteError";
import { NotFoundPage } from "@/pages/StatusPage";

/** When an area itself doesn't load, its menu is missing too. */
const OUTSIDE = (
  <SiteFrame>
    <RouteError />
  </SiteFrame>
);

/*
 * Only the home page ships in the first download. Every other page is fetched when it is first
 * opened, so a visitor from a search result doesn't wait for the forms and dashboards.
 */
export const routes: RouteObject[] = [
  {
    element: <AppLayout />,
    hydrateFallbackElement: <PageSpinner label="Loading" />,
    children: [
      {
        element: (
          <SiteFrame>
            <Outlet />
          </SiteFrame>
        ),
        children: [
          {
            errorElement: <RouteError />,
            children: [
              { index: true, element: <HomePage /> },
              {
                path: "tours",
                lazy: async () => {
                  const { ToursPage } = await import("@/features/tours/ToursPage");
                  return { element: <ToursPage /> };
                },
              },
              {
                path: "tours/:tourId/:slug?",
                lazy: async () => {
                  const { TourPage } = await import("@/features/tours/TourPage");
                  return { element: <TourPage /> };
                },
              },
              {
                path: "tours/:tourId/:slug/book",
                lazy: async () => {
                  const { BookPage } = await import("@/features/bookings/BookPage");
                  return {
                    element: (
                      <RequireAuth roles={["traveler"]}>
                        <BookPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "login",
                lazy: async () => {
                  const { LoginPage } = await import("@/features/auth/LoginPage");
                  return {
                    element: (
                      <RedirectIfSignedIn>
                        <LoginPage />
                      </RedirectIfSignedIn>
                    ),
                  };
                },
              },
              {
                path: "register",
                lazy: async () => {
                  const { RegisterPage } = await import("@/features/auth/RegisterPage");
                  return {
                    element: (
                      <RedirectIfSignedIn>
                        <RegisterPage />
                      </RedirectIfSignedIn>
                    ),
                  };
                },
              },
              {
                path: "forgot-password",
                lazy: async () => {
                  const { ForgotPasswordPage } = await import("@/features/auth/ForgotPasswordPage");
                  return { element: <ForgotPasswordPage /> };
                },
              },
              {
                path: "reset-password",
                lazy: async () => {
                  const { ResetPasswordPage } = await import("@/features/auth/ResetPasswordPage");
                  return { element: <ResetPasswordPage /> };
                },
              },
              {
                path: "account/profile",
                lazy: async () => {
                  const { ProfilePage } = await import("@/features/account/ProfilePage");
                  return {
                    element: (
                      <RequireAuth>
                        <ProfilePage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "notifications",
                lazy: async () => {
                  const { NotificationsPage } =
                    await import("@/features/notifications/NotificationsPage");
                  return {
                    element: (
                      <RequireAuth>
                        <NotificationsPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "notifications/settings",
                lazy: async () => {
                  const { PreferencesPage } =
                    await import("@/features/notifications/PreferencesPage");
                  return {
                    element: (
                      <RequireAuth>
                        <PreferencesPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "account/bookings",
                lazy: async () => {
                  const { MyBookingsPage } = await import("@/features/bookings/MyBookingsPage");
                  return {
                    element: (
                      <RequireAuth roles={["traveler"]}>
                        <MyBookingsPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "account/bookings/:bookingId",
                lazy: async () => {
                  const { BookingPage } = await import("@/features/bookings/BookingPage");
                  return {
                    element: (
                      <RequireAuth roles={["traveler"]}>
                        <BookingPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "account/bookings/:bookingId/payment",
                lazy: async () => {
                  const { PaymentPage } = await import("@/features/bookings/PaymentPage");
                  return {
                    element: (
                      <RequireAuth roles={["traveler"]}>
                        <PaymentPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "account/bookings/:bookingId/confirmation",
                lazy: async () => {
                  const { ConfirmationPage } = await import("@/features/bookings/ConfirmationPage");
                  return {
                    element: (
                      <RequireAuth roles={["traveler"]}>
                        <ConfirmationPage />
                      </RequireAuth>
                    ),
                  };
                },
              },
              {
                path: "privacy",
                lazy: async () => {
                  const { PrivacyPage } = await import("@/pages/PrivacyPage");
                  return { element: <PrivacyPage /> };
                },
              },
              {
                path: "forbidden",
                lazy: async () => {
                  const { ForbiddenPage } = await import("@/pages/StatusPage");
                  return { element: <ForbiddenPage /> };
                },
              },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
        ],
      },
      {
        path: "provider",
        errorElement: OUTSIDE,
        lazy: async () => {
          const { ProviderLayout } = await import("@/features/provider/ProviderLayout");
          return {
            element: (
              <RequireAuth roles={["provider"]}>
                <ProviderLayout />
              </RequireAuth>
            ),
          };
        },
        children: [
          {
            errorElement: <RouteError />,
            children: [
              {
                index: true,
                lazy: async () => {
                  const { DashboardPage } = await import("@/features/provider/DashboardPage");
                  return { element: <DashboardPage /> };
                },
              },
              {
                path: "profile",
                lazy: async () => {
                  const { BusinessProfilePage } =
                    await import("@/features/provider/BusinessProfilePage");
                  return { element: <BusinessProfilePage /> };
                },
              },
              {
                lazy: async () => {
                  const { SellerPages } = await import("@/features/provider/ProviderLayout");
                  return { element: <SellerPages /> };
                },
                children: [
                  {
                    path: "tours",
                    lazy: async () => {
                      const { OwnToursPage } =
                        await import("@/features/provider/tours/OwnToursPage");
                      return { element: <OwnToursPage /> };
                    },
                  },
                  {
                    path: "tours/new",
                    lazy: async () => {
                      const { NewTourPage } = await import("@/features/provider/tours/NewTourPage");
                      return { element: <NewTourPage /> };
                    },
                  },
                  {
                    path: "tours/:tourId",
                    lazy: async () => {
                      const { OwnTourPage } = await import("@/features/provider/tours/OwnTourPage");
                      return { element: <OwnTourPage /> };
                    },
                  },
                  {
                    path: "tours/:tourId/dates",
                    lazy: async () => {
                      const { OwnDatesPage } =
                        await import("@/features/provider/tours/OwnDatesPage");
                      return { element: <OwnDatesPage /> };
                    },
                  },
                  {
                    path: "earnings",
                    lazy: async () => {
                      const { EarningsPage } =
                        await import("@/features/provider/earnings/EarningsPage");
                      return { element: <EarningsPage /> };
                    },
                  },
                  {
                    path: "payouts",
                    lazy: async () => {
                      const { ProviderPayoutsPage } =
                        await import("@/features/provider/payouts/PayoutsPage");
                      return { element: <ProviderPayoutsPage /> };
                    },
                  },
                  {
                    path: "payouts/:id",
                    lazy: async () => {
                      const { ProviderPayoutPage } =
                        await import("@/features/provider/payouts/PayoutPage");
                      return { element: <ProviderPayoutPage /> };
                    },
                  },
                  {
                    path: "insights",
                    lazy: async () => {
                      const { InsightsPage } =
                        await import("@/features/provider/insights/InsightsPage");
                      return { element: <InsightsPage /> };
                    },
                  },
                  {
                    path: "bookings",
                    lazy: async () => {
                      const { ProviderBookingsPage } =
                        await import("@/features/provider/bookings/ProviderBookingsPage");
                      return { element: <ProviderBookingsPage /> };
                    },
                  },
                  {
                    path: "bookings/:bookingId",
                    lazy: async () => {
                      const { ProviderBookingPage } =
                        await import("@/features/provider/bookings/ProviderBookingPage");
                      return { element: <ProviderBookingPage /> };
                    },
                  },
                ],
              },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
        ],
      },
      {
        path: "admin",
        errorElement: OUTSIDE,
        lazy: async () => {
          const { AdminLayout } = await import("@/features/admin/AdminLayout");
          return {
            element: (
              <RequireAuth roles={["admin"]}>
                <AdminLayout />
              </RequireAuth>
            ),
          };
        },
        children: [
          {
            errorElement: <RouteError />,
            children: [
              {
                index: true,
                lazy: async () => {
                  const { AdminDashboardPage } = await import("@/features/admin/DashboardPage");
                  return { element: <AdminDashboardPage /> };
                },
              },
              {
                path: "providers",
                lazy: async () => {
                  const { ProvidersPage } =
                    await import("@/features/admin/providers/ProvidersPage");
                  return { element: <ProvidersPage /> };
                },
              },
              {
                path: "providers/:id",
                lazy: async () => {
                  const { ProviderPage } = await import("@/features/admin/providers/ProviderPage");
                  return { element: <ProviderPage /> };
                },
              },
              {
                path: "users",
                lazy: async () => {
                  const { UsersPage } = await import("@/features/admin/users/UsersPage");
                  return { element: <UsersPage /> };
                },
              },
              {
                path: "users/:id",
                lazy: async () => {
                  const { UserPage } = await import("@/features/admin/users/UserPage");
                  return { element: <UserPage /> };
                },
              },
              {
                path: "tours",
                lazy: async () => {
                  const { AdminToursPage } = await import("@/features/admin/tours/AdminToursPage");
                  return { element: <AdminToursPage /> };
                },
              },
              {
                path: "tours/:id",
                lazy: async () => {
                  const { AdminTourPage } = await import("@/features/admin/tours/AdminTourPage");
                  return { element: <AdminTourPage /> };
                },
              },
              {
                path: "bookings",
                lazy: async () => {
                  const { AdminBookingsPage } =
                    await import("@/features/admin/bookings/AdminBookingsPage");
                  return { element: <AdminBookingsPage /> };
                },
              },
              {
                path: "bookings/:id",
                lazy: async () => {
                  const { AdminBookingPage } =
                    await import("@/features/admin/bookings/AdminBookingPage");
                  return { element: <AdminBookingPage /> };
                },
              },
              {
                path: "payments",
                lazy: async () => {
                  const { PaymentsPage } = await import("@/features/admin/payments/PaymentsPage");
                  return { element: <PaymentsPage /> };
                },
              },
              {
                path: "payouts",
                lazy: async () => {
                  const { PayoutsPage } = await import("@/features/admin/payouts/PayoutsPage");
                  return { element: <PayoutsPage /> };
                },
              },
              {
                path: "payouts/prepare/:id",
                lazy: async () => {
                  const { PreparePayoutPage } =
                    await import("@/features/admin/payouts/PreparePayoutPage");
                  return { element: <PreparePayoutPage /> };
                },
              },
              {
                path: "payouts/:id",
                lazy: async () => {
                  const { PayoutPage } = await import("@/features/admin/payouts/PayoutPage");
                  return { element: <PayoutPage /> };
                },
              },
              {
                path: "reviews",
                lazy: async () => {
                  const { ReviewsPage } = await import("@/features/admin/reviews/ReviewsPage");
                  return { element: <ReviewsPage /> };
                },
              },
              {
                path: "categories",
                lazy: async () => {
                  const { CategoriesPage } = await import("@/features/admin/catalog/CatalogPages");
                  return { element: <CategoriesPage /> };
                },
              },
              {
                path: "destinations",
                lazy: async () => {
                  const { DestinationsPage } =
                    await import("@/features/admin/catalog/CatalogPages");
                  return { element: <DestinationsPage /> };
                },
              },
              {
                path: "cancellation-policies",
                lazy: async () => {
                  const { PoliciesPage } = await import("@/features/admin/policies/PoliciesPage");
                  return { element: <PoliciesPage /> };
                },
              },
              {
                path: "notifications",
                lazy: async () => {
                  const { NotificationsAdminPage } =
                    await import("@/features/admin/notifications/NotificationsAdminPage");
                  return { element: <NotificationsAdminPage /> };
                },
              },
              {
                path: "media",
                lazy: async () => {
                  const { MediaPage } = await import("@/features/admin/media/MediaPage");
                  return { element: <MediaPage /> };
                },
              },
              {
                path: "analytics",
                lazy: async () => {
                  const { AnalyticsPage } =
                    await import("@/features/admin/analytics/AnalyticsPage");
                  return { element: <AnalyticsPage /> };
                },
              },
              {
                path: "search",
                lazy: async () => {
                  const { SearchPage } = await import("@/features/admin/search/SearchPage");
                  return { element: <SearchPage /> };
                },
              },
              {
                path: "pricing",
                lazy: async () => {
                  const { PricingPage } = await import("@/features/admin/pricing/PricingPage");
                  return { element: <PricingPage /> };
                },
              },
              {
                path: "settings",
                lazy: async () => {
                  const { SettingsPage } = await import("@/features/admin/settings/SettingsPage");
                  return { element: <SettingsPage /> };
                },
              },
              {
                path: "blocks",
                lazy: async () => {
                  const { BlocksPage } = await import("@/features/admin/blocks/BlocksPage");
                  return { element: <BlocksPage /> };
                },
              },
              {
                path: "api-keys",
                lazy: async () => {
                  const { ApiKeysPage } = await import("@/features/admin/api-keys/ApiKeysPage");
                  return { element: <ApiKeysPage /> };
                },
              },
              {
                path: "audit-log",
                lazy: async () => {
                  const { AuditLogPage } = await import("@/features/admin/audit/AuditLogPage");
                  return { element: <AuditLogPage /> };
                },
              },
              { path: "*", element: <NotFoundPage /> },
            ],
          },
        ],
      },
    ],
  },
];

/** The open page as written above, such as /tours/:tourId/:slug?, never its real address. */
export function pagePattern(matches: { route: { path?: string } }[]): string {
  return `/${matches.flatMap(({ route }) => route.path ?? []).join("/")}`;
}

export function createAppRouter() {
  const router = createBrowserRouter(routes);
  nameThePage(() => pagePattern(router.state.matches));
  return router;
}
