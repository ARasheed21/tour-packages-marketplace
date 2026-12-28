import {
  infiniteQueryOptions,
  keepPreviousData,
  type QueryClient,
  queryOptions,
} from "@tanstack/react-query";

import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";
import type { BookingStatus } from "@/features/bookings/api";
import type { TourStatus } from "@/features/provider/api";
import { stopLoading } from "@/lib/query";

type Schemas = components["schemas"];
export type AdminProvider = Schemas["AdminProviderOut"];
export type ApprovalStatus = Schemas["ApprovalStatus"];
export type AdminUser = Schemas["UserOut"];
export type UserStatus = Schemas["UserStatus"];
export type Role = Schemas["UserRole"];
export type AdminTour = Schemas["AdminTourOut"];
export type AdminBooking = Schemas["AdminBookingOut"];
export type Canceller = Schemas["CancelledBy"];
export type AdminReview = Schemas["AdminReviewOut"];
export type ReviewStatus = Schemas["ReviewStatus"];
export type Category = Schemas["CategoryOut"];
export type Destination = Schemas["DestinationOut"];
export type Settings = Schemas["PlatformSettings"];
export type AuditEvent = Schemas["AuditEventOut"];
export type AuditVerdict = Schemas["AuditVerifyOut"];
export type Delivery = Schemas["AdminDeliveryOut"];
export type DeliveryStatus = Schemas["DeliveryStatus"];
export type Channel = Schemas["Channel"];
export type AdminNotification = Schemas["AdminNotificationOut"];
export type Attempt = Schemas["AttemptOut"];
export type AdminPayment = Schemas["AdminPaymentOut"];
export type AdminPaymentRow = Schemas["AdminPaymentRow"];
export type AdminRefund = Schemas["AdminRefundOut"];
export type ExchangeRates = Schemas["ExchangeRatesOut"];
export type DeadEvent = Schemas["AdminEventOut"];
export type AnnouncementInput = Schemas["AnnouncementCreate"];
export type Audience = AnnouncementInput["audience"];

const PER_PAGE = 20;

/** Other people change these at any time, so coming back to the tab asks again. */
export const FRESH = { refetchOnWindowFocus: true } as const;

export interface AdminPage<T> {
  items: T[];
  page: { next_cursor: string | null; total: number };
}
interface PageQuery {
  limit: number;
  cursor?: string;
}
export type LoadPage<T> = (page: PageQuery, signal: AbortSignal) => Promise<AdminPage<T>>;

/** A list, with the filters as part of its key. */
export function listQuery<T>(name: string, filter: object, load: LoadPage<T>) {
  return infiniteQueryOptions({
    queryKey: ["admin", name, "list", filter],
    queryFn: ({ pageParam, signal }) =>
      load({ limit: PER_PAGE, ...(pageParam ? { cursor: pageParam } : {}) }, signal),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.page.next_cursor,
    // The old list stays, dimmed, until the new one arrives.
    placeholderData: keepPreviousData,
    ...FRESH,
  });
}

/** Only how many there are. */
export function countQuery<T>(name: string, filter: object, load: LoadPage<T>) {
  return queryOptions({
    queryKey: ["admin", name, "count", filter],
    queryFn: async ({ signal }) => (await load({ limit: 1 }, signal)).page.total,
    ...FRESH,
  });
}

export function oneQuery<T>(name: string, id: string, load: (signal: AbortSignal) => Promise<T>) {
  return queryOptions({
    queryKey: ["admin", name, "one", id],
    queryFn: ({ signal }) => load(signal),
    ...FRESH,
  });
}

/** A decision can change other things too, such as the tours of a suspended provider. */
export function forgetAll(queryClient: QueryClient): void {
  for (const area of ["admin", "tours", "catalog"])
    void queryClient.invalidateQueries({ queryKey: [area] });
}

/** After a decision: shows the answer at once, and has everything else loaded again. */
export function keepOne(
  queryClient: QueryClient,
  name: "providers" | "users" | "tours" | "bookings" | "payouts",
  data: { id: string },
): void {
  const queryKey = ["admin", name, "one", data.id];
  stopLoading(queryClient, queryKey);
  queryClient.setQueryData(queryKey, data);
  forgetAll(queryClient);
}

// --- providers ----------------------------------------------------------------------

export interface ProviderFilter {
  status: ApprovalStatus | null;
  q: string | null;
}

function loadProviders({ status, q }: ProviderFilter): LoadPage<AdminProvider> {
  return (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/providers", {
        params: { query: { approval_status: status, q, ...page } },
        signal,
      }),
    );
}

export function providersQuery(filter: ProviderFilter) {
  return listQuery("providers", filter, loadProviders(filter));
}

export function providerCountQuery(status: ApprovalStatus) {
  const filter = { status, q: null };
  return countQuery("providers", filter, loadProviders(filter));
}

export function providerQuery(id: string) {
  return oneQuery("providers", id, (signal) =>
    unwrap(
      api.GET("/api/v1/admin/providers/{provider_id}", {
        params: { path: { provider_id: id } },
        signal,
      }),
    ),
  );
}

export function approveProvider(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/providers/{provider_id}/approve", {
      params: { path: { provider_id: id } },
    }),
  );
}

export function rejectProvider(id: string, reason: string) {
  return unwrap(
    api.POST("/api/v1/admin/providers/{provider_id}/reject", {
      params: { path: { provider_id: id } },
      body: { reason },
    }),
  );
}

export function suspendProvider(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/providers/{provider_id}/suspend", {
      params: { path: { provider_id: id } },
    }),
  );
}

/** Whether travelers pay this provider's new bookings online. */
export function setOnlinePayments(id: string, enabled: boolean) {
  return unwrap(
    api.PUT("/api/v1/admin/providers/{provider_id}/online-payments", {
      params: { path: { provider_id: id } },
      body: { enabled },
    }),
  );
}

/** What the provider earned online, and the end of their bank account. */
export function providerBalanceQuery(id: string) {
  return queryOptions({
    queryKey: ["admin", "providers", "balance", id],
    queryFn: ({ signal }) =>
      unwrap(
        api.GET("/api/v1/admin/providers/{provider_id}/balance", {
          params: { path: { provider_id: id } },
          signal,
        }),
      ),
  });
}

/** The whole account. The API records who looked, so only ask when somebody wants to see it. */
export function revealBankAccount(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/providers/{provider_id}/payout-details/reveal", {
      params: { path: { provider_id: id } },
    }),
  );
}

// --- users --------------------------------------------------------------------------

export interface UserFilter {
  role: Role | null;
  status: UserStatus | null;
  q: string | null;
}

function loadUsers(filter: UserFilter): LoadPage<AdminUser> {
  return (page, signal) =>
    unwrap(api.GET("/api/v1/admin/users", { params: { query: { ...filter, ...page } }, signal }));
}

export function usersQuery(filter: UserFilter) {
  return listQuery("users", filter, loadUsers(filter));
}

export const userCountQuery = countQuery(
  "users",
  {},
  loadUsers({ role: null, status: null, q: null }),
);

export function userQuery(id: string) {
  return oneQuery("users", id, (signal) =>
    unwrap(api.GET("/api/v1/admin/users/{user_id}", { params: { path: { user_id: id } }, signal })),
  );
}

export function setUserStatus(id: string, status: UserStatus, reason: string | null) {
  return unwrap(
    api.PATCH("/api/v1/admin/users/{user_id}/status", {
      params: { path: { user_id: id } },
      body: { status, reason },
    }),
  );
}

// --- tours --------------------------------------------------------------------------

export interface TourFilter {
  status: TourStatus | null;
  provider: string | null;
}

function loadTours(filter: TourFilter): LoadPage<AdminTour> {
  return (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/tours", {
        params: { query: { status: filter.status, provider_id: filter.provider, ...page } },
        signal,
      }),
    );
}

export function toursQuery(filter: TourFilter) {
  return listQuery("tours", filter, loadTours(filter));
}

export function tourCountQuery(status: TourStatus) {
  const filter = { status, provider: null };
  return countQuery("tours", filter, loadTours(filter));
}

export function tourQuery(id: string) {
  return oneQuery("tours", id, (signal) =>
    unwrap(api.GET("/api/v1/admin/tours/{tour_id}", { params: { path: { tour_id: id } }, signal })),
  );
}

/** Approves only the version that was sent at `submittedAt`, the one the admin has read. */
export function approveTour(id: string, submittedAt: string | null) {
  return unwrap(
    api.POST("/api/v1/admin/tours/{tour_id}/approve", {
      params: { path: { tour_id: id } },
      body: { submitted_at: submittedAt },
    }),
  );
}

export function rejectTour(id: string, reason: string) {
  return unwrap(
    api.POST("/api/v1/admin/tours/{tour_id}/reject", {
      params: { path: { tour_id: id } },
      body: { reason },
    }),
  );
}

export type TourAction = "hide" | "restore" | "archive" | "feature" | "unfeature";

export function changeTour(id: string, action: TourAction) {
  return unwrap(
    api.POST(`/api/v1/admin/tours/{tour_id}/${action}`, { params: { path: { tour_id: id } } }),
  );
}

// --- bookings -----------------------------------------------------------------------

export interface BookingFilter {
  status: BookingStatus | null;
  provider: string | null;
  traveler: string | null;
  tour: string | null;
  /** The first and the last tour date, included. */
  from: string | null;
  to: string | null;
  cancelledBy?: Canceller | null;
  /** Only bookings a traveler reported a problem with. */
  held?: boolean;
}

function loadBookings(filter: BookingFilter): LoadPage<AdminBooking> {
  return (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/bookings", {
        params: {
          query: {
            status: filter.status,
            provider_id: filter.provider,
            traveler_id: filter.traveler,
            tour_id: filter.tour,
            date_from: filter.from,
            date_to: filter.to,
            cancelled_by: filter.cancelledBy,
            held: filter.held || undefined,
            ...page,
          },
        },
        signal,
      }),
    );
}

export function bookingsQuery(filter: BookingFilter) {
  return listQuery("bookings", filter, loadBookings(filter));
}

export function bookingCountQuery(status: BookingStatus) {
  const filter = { status, provider: null, traveler: null, tour: null, from: null, to: null };
  return countQuery("bookings", filter, loadBookings(filter));
}

export function bookingQuery(id: string) {
  return oneQuery("bookings", id, (signal) =>
    unwrap(
      api.GET("/api/v1/admin/bookings/{booking_id}", {
        params: { path: { booking_id: id } },
        signal,
      }),
    ),
  );
}

/** The payment of an online booking. 404 until somebody has tried to pay. */
export function bookingPaymentQuery(id: string) {
  return oneQuery("booking-payments", id, (signal) =>
    unwrap(
      api.GET("/api/v1/admin/bookings/{booking_id}/payment", {
        params: { path: { booking_id: id } },
        signal,
      }),
    ),
  );
}

export const exchangeRatesQuery = queryOptions({
  queryKey: ["admin", "exchange-rates"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/exchange-rates", { signal })),
  ...FRESH,
});

/** Lets payments use a rate that is far from the one before. */
export function confirmExchangeRate(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/exchange-rates/{rate_id}/confirm", {
      params: { path: { rate_id: id } },
    }),
  );
}

export function updateBooking(
  id: string,
  body:
    | Schemas["AdminBookingCancel"]
    | Schemas["AdminBookingComplete"]
    | Schemas["AdminBookingNoShow"]
    | Schemas["AdminHoldRelease"],
) {
  return unwrap(
    api.PATCH("/api/v1/admin/bookings/{booking_id}", {
      params: { path: { booking_id: id } },
      body,
    }),
  );
}

// --- payments -----------------------------------------------------------------------

export type PaymentShow = "paid" | "attention" | "on_its_way" | "refunded";

const PAYMENT_QUERY = {
  paid: { state: "paid" },
  attention: { needs_attention: true },
  on_its_way: { refund: "on_its_way" },
  refunded: { refund: "done" },
} as const;

function loadPayments(show: PaymentShow | null): LoadPage<AdminPaymentRow> {
  return (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/payments", {
        params: { query: { ...(show ? PAYMENT_QUERY[show] : {}), ...page } },
        signal,
      }),
    );
}

export function paymentsQuery(show: PaymentShow | null) {
  return listQuery("payments", { show }, loadPayments(show));
}

export const paymentsToSolveQuery = countQuery(
  "payments",
  { show: "attention" },
  loadPayments("attention"),
);

/** `left` is what the page shows as left. The API refuses when it isn't right any more. */
export function refundPayment(id: string, body: Schemas["RefundRequest"]): Promise<AdminPayment> {
  return unwrap(
    api.POST("/api/v1/admin/payments/{payment_id}/refunds", {
      params: { path: { payment_id: id } },
      body,
    }),
  );
}

export function retryRefund(id: string): Promise<AdminPayment> {
  return unwrap(
    api.POST("/api/v1/admin/payments/refunds/{refund_id}/retry", {
      params: { path: { refund_id: id } },
    }),
  );
}

export function finishRefund(id: string): Promise<AdminPayment> {
  return unwrap(
    api.POST("/api/v1/admin/payments/refunds/{refund_id}/finish", {
      params: { path: { refund_id: id } },
    }),
  );
}

export function keepBookingPayment(
  queryClient: QueryClient,
  bookingId: string,
  payment: AdminPayment,
): void {
  const { queryKey } = bookingPaymentQuery(bookingId);
  stopLoading(queryClient, queryKey);
  queryClient.setQueryData<AdminPayment>(queryKey, payment);
  forgetAll(queryClient);
}

// --- reviews ------------------------------------------------------------------------

export interface ReviewFilter {
  status: ReviewStatus | null;
  rating: number | null;
  tour: string | null;
}

export function reviewsQuery(filter: ReviewFilter) {
  return listQuery("reviews", filter, (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/reviews", {
        params: {
          query: { status: filter.status, rating: filter.rating, tour_id: filter.tour, ...page },
        },
        signal,
      }),
    ),
  );
}

export function moderateReview(id: string, action: "hide" | "restore") {
  return unwrap(
    api.POST(`/api/v1/admin/reviews/{review_id}/${action}`, {
      params: { path: { review_id: id } },
    }),
  );
}

// --- categories and destinations ------------------------------------------------------

export const categoriesQuery = queryOptions({
  queryKey: ["admin", "categories"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/categories", { signal })),
});

export const destinationsQuery = queryOptions({
  queryKey: ["admin", "destinations"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/destinations", { signal })),
});

export function createCategory(body: Schemas["CategoryCreate"]) {
  return unwrap(api.POST("/api/v1/admin/categories", { body }));
}

export function updateCategory(id: string, body: Schemas["CategoryUpdate"]) {
  return unwrap(
    api.PATCH("/api/v1/admin/categories/{category_id}", {
      params: { path: { category_id: id } },
      body,
    }),
  );
}

export function createDestination(body: Schemas["DestinationCreate"]) {
  return unwrap(api.POST("/api/v1/admin/destinations", { body }));
}

export function updateDestination(id: string, body: Schemas["DestinationUpdate"]) {
  return unwrap(
    api.PATCH("/api/v1/admin/destinations/{destination_id}", {
      params: { path: { destination_id: id } },
      body,
    }),
  );
}

// --- cancellation policies ------------------------------------------------------------

export const policiesQuery = queryOptions({
  queryKey: ["admin", "cancellation-policies"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/cancellation-policies", { signal })),
});

export function createPolicy(body: Schemas["CancellationPolicyCreate"]) {
  return unwrap(api.POST("/api/v1/admin/cancellation-policies", { body }));
}

export function updatePolicy(id: string, body: Schemas["CancellationPolicyUpdate"]) {
  return unwrap(
    api.PATCH("/api/v1/admin/cancellation-policies/{policy_id}", {
      params: { path: { policy_id: id } },
      body,
    }),
  );
}

// --- settings -----------------------------------------------------------------------

export const settingsQuery = queryOptions({
  queryKey: ["admin", "settings"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/settings", { signal })),
});

export function updateSettings(body: Schemas["PlatformSettingsUpdate"]) {
  return unwrap(api.PATCH("/api/v1/admin/settings", { body }));
}

// --- notifications --------------------------------------------------------------------

export interface DeliveryFilter {
  status: DeliveryStatus | null;
  channel: Channel | null;
  type: string | null;
}

export function deliveriesQuery(filter: DeliveryFilter) {
  return listQuery("notifications", filter, (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/notifications", { params: { query: { ...filter, ...page } }, signal }),
    ),
  );
}

export function notificationQuery(id: string) {
  return oneQuery("notifications", id, (signal) =>
    unwrap(
      api.GET("/api/v1/admin/notifications/{notification_id}", {
        params: { path: { notification_id: id } },
        signal,
      }),
    ),
  );
}

/** Queues its failed emails again. */
export function retryNotification(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/notifications/{notification_id}/retry", {
      params: { path: { notification_id: id } },
    }),
  );
}

export const deadEventsQuery = listQuery("events", {}, (page, signal) =>
  unwrap(
    api.GET("/api/v1/admin/events", { params: { query: { status: "dead", ...page } }, signal }),
  ),
);

export function retryEvent(id: string) {
  return unwrap(
    api.POST("/api/v1/admin/events/{event_id}/retry", { params: { path: { event_id: id } } }),
  );
}

export function publishAnnouncement(body: AnnouncementInput) {
  return unwrap(api.POST("/api/v1/admin/announcements", { body }));
}

// --- audit log ----------------------------------------------------------------------

export interface AuditFilter {
  type: string | null;
  entity: string | null;
  actor: string | null;
  by: "user" | "system" | null;
  /** Moments, such as "2026-12-13T22:00:00.000Z". */
  from: string | null;
  to: string | null;
}

/** One step of the integrity check: up to 5000 entries, from where the last step stopped. */
export function verifyAudit(fromSeq: number | null): Promise<AuditVerdict> {
  return unwrap(
    api.GET("/api/v1/admin/audit-events/verify", {
      params: { query: { from_seq: fromSeq } },
    }),
  );
}

export function auditQuery(filter: AuditFilter) {
  return listQuery("audit", filter, (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/audit-events", {
        params: {
          query: {
            entity_type: filter.type,
            entity_id: filter.entity,
            actor_id: filter.actor,
            actor_type: filter.by,
            created_from: filter.from,
            created_to: filter.to,
            ...page,
          },
        },
        signal,
      }),
    ),
  );
}

// --- media ------------------------------------------------------------------------------

export type AdminMedia = Schemas["AdminMediaOut"];
export type MediaUsage = Schemas["MediaUsage"];
export type MediaStatus = Schemas["MediaStatus"];
export type RemovalReason = Schemas["MediaRemove"]["reason_code"];

export interface MediaFilter {
  status: MediaStatus | null;
  purpose: string | null;
  attached: "true" | "false" | null;
  owner: string | null;
}

export function mediaQuery(filter: MediaFilter) {
  return listQuery("media", filter, (page, signal) =>
    unwrap(
      api.GET("/api/v1/admin/media", {
        params: {
          query: {
            status: filter.status,
            purpose: filter.purpose,
            attached: filter.attached === null ? null : filter.attached === "true",
            owner_id: filter.owner,
            ...page,
          },
        },
        signal,
      }),
    ),
  );
}

export const mediaUsageQuery = queryOptions({
  queryKey: ["admin", "media", "usage"],
  queryFn: ({ signal }) => unwrap(api.GET("/api/v1/admin/media/usage", { signal })),
  ...FRESH,
});

export function removeMedia(id: string, reason: RemovalReason) {
  return unwrap(
    api.DELETE("/api/v1/admin/media/{media_id}", {
      params: { path: { media_id: id } },
      body: { reason_code: reason },
    }),
  );
}

// --- analytics --------------------------------------------------------------------------

export type AnalyticsHealth = Schemas["HealthOut"];

export function analyticsHealthQuery(days: number) {
  return queryOptions({
    queryKey: ["admin", "analytics", "health", days],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/admin/analytics/health", { params: { query: { days } }, signal })),
    placeholderData: keepPreviousData,
    ...FRESH,
  });
}

// --- pricing ----------------------------------------------------------------------------

export type PricingReport = Schemas["PricingReportOut"];

export function pricingReportQuery(days: number) {
  return queryOptions({
    queryKey: ["admin", "pricing", days],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/admin/pricing/report", { params: { query: { days } }, signal })),
    placeholderData: keepPreviousData,
    ...FRESH,
  });
}

// --- search -----------------------------------------------------------------------------

export type SearchReport = Schemas["SearchReportOut"];

export function searchReportQuery(days: number) {
  return queryOptions({
    queryKey: ["admin", "search", days],
    queryFn: ({ signal }) =>
      unwrap(api.GET("/api/v1/admin/search/report", { params: { query: { days } }, signal })),
    placeholderData: keepPreviousData,
    ...FRESH,
  });
}
