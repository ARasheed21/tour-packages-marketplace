import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarX, ChevronLeft } from "lucide-react";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import type { z } from "zod";

import { useSeen, useTrack } from "@/analytics/AnalyticsContext";
import { ApiError } from "@/api/errors";
import { useAuth } from "@/auth/AuthContext";
import type { User } from "@/auth/session";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { EmptyState, LoadError, Skeleton } from "@/components/ui/states";
import { Stepper } from "@/components/ui/stepper";
import type { CancellationTerms } from "@/features/cancellation/terms";
import { type Tour, type TourDate, tourDatesQuery, tourQuery } from "@/features/tours/api";
import { TourGone } from "@/features/tours/components/TourGone";
import { tourPath } from "@/features/tours/paths";
import { listedPrice, priceOf, pricesDiffer } from "@/features/tours/price";
import { applyApiError } from "@/lib/form-errors";
import { formatClock, formatDate, formatPlaces, formatPrice } from "@/lib/format";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import { type BookingInput, createBooking, keepBooking } from "./api";
import { BookingSummary } from "./components/BookingSummary";
import { refusalReason, useQuoteSeen } from "./counting";
import { bookingsPath, confirmationPath } from "./paths";
import { bookingSchema, groupMessage, placesMessage, TRAVELER_COUNT } from "./schemas";

type Schema = ReturnType<typeof bookingSchema>;
type FormInput = z.input<Schema>;
type FormOutput = z.output<Schema>;

export function BookPage() {
  const { tourId = "" } = useParams();
  return isUuid(tourId) ? <LoadedForm key={tourId} tourId={tourId} /> : <TourGone />;
}

function LoadedForm({ tourId }: { tourId: string }) {
  const { user } = useAuth();
  const tour = useQuery(tourQuery(tourId));
  const dates = useQuery(tourDatesQuery(tourId));

  for (const { error } of [tour, dates]) {
    if (error instanceof ApiError && error.status === 404) return <TourGone />;
  }
  if (tour.isLoadingError || dates.isLoadingError) {
    const failed = tour.isLoadingError ? tour : dates;
    return (
      <div className="mx-auto max-w-5xl px-4 py-10 sm:px-6">
        <LoadError
          title="The booking form didn't load"
          error={failed.error}
          retrying={failed.isFetching}
          onRetry={() => void failed.refetch()}
        />
      </div>
    );
  }
  if (!tour.data || !dates.data || !user) {
    return (
      <div role="status" className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        <span className="sr-only">Loading the booking form</span>
        <Skeleton className="h-8 w-1/2" />
        <Skeleton className="mt-6 h-96 rounded-card" />
      </div>
    );
  }
  return <BookTour tour={tour.data} dates={dates.data} user={user} />;
}

function BookTour({ tour, dates, user }: { tour: Tour; dates: TourDate[]; user: User }) {
  useDocumentTitle(`Request to book ${tour.title}`);
  const [params] = useSearchParams();
  // The dates a request was sent with. They stay until there is a clear answer: a request that
  // arrived holds places itself, so newer numbers would stop the traveler from sending it again.
  // So does the policy, because the same request has to name the same one.
  const [asked, setAsked] = useState<{ tour: Tour; dates: TourDate[] } | null>(null);
  // The policy the API named when it refused. The page's own data can be a minute old, so asking
  // for the tour again could bring the old one back.
  const [newer, setNewer] = useState<{ than: string | null; terms: CancellationTerms } | null>(
    null,
  );
  // The same for the prices, each for the date it is about.
  const [newPrices, setNewPrices] = useState<Record<string, { than: string; price: string }>>({});
  const loaded = tour.cancellation_terms;
  const current = {
    ...tour,
    ...(newer && loaded && newer.than === loaded.policy_id
      ? { cancellation_terms: newer.terms }
      : {}),
  };
  const priced = dates.map((date) => {
    const newPrice = newPrices[date.id];
    return newPrice && newPrice.than === priceOf(tour, date)
      ? { ...date, price_per_person: newPrice.price }
      : date;
  });
  const shown = asked ?? { tour: current, dates: priced };
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8">
      <Link
        to={tourPath(tour, { month: params.get("month"), date: params.get("date") })}
        className="inline-flex items-center gap-1 rounded-control py-1 text-sm font-semibold text-primary underline-offset-4 hover:underline"
      >
        <ChevronLeft className="size-4" aria-hidden />
        Back to the tour
      </Link>
      <h1 className="mt-2 text-[clamp(1.35rem,2.5vw,1.75rem)] leading-[1.3] font-bold">
        Request to book
      </h1>
      <div className="mt-6">
        {shown.dates.some((date) => date.available_capacity > 0) ? (
          <BookingForm
            tour={shown.tour}
            dates={shown.dates}
            user={user}
            onSend={() => setAsked(shown)}
            onRefused={() => setAsked(null)}
            onPolicyChanged={(terms) => setNewer({ than: loaded?.policy_id ?? null, terms })}
            onPriceChanged={(dateId, price) => {
              const than = priceOf(
                tour,
                dates.find(({ id }) => id === dateId),
              );
              setNewPrices((old) => ({ ...old, [dateId]: { than, price } }));
            }}
          />
        ) : (
          <EmptyState
            icon={<CalendarX aria-hidden />}
            title="No places are open right now"
            action={
              <Button asChild>
                <Link to="/tours">See other tours</Link>
              </Button>
            }
          >
            Every date of this tour is sold out or closed. New dates appear on the tour's page.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

/** What to start with: the date from the address, or the only one there is. */
function firstDate(dates: TourDate[], wanted: string | null): string {
  const open = dates.filter((date) => date.available_capacity > 0);
  if (wanted) return open.find(({ id }) => id === wanted)?.id ?? "";
  return open.length === 1 ? (open[0]?.id ?? "") : "";
}

/**
 * Whether a refusal proves that no request of this attempt was saved. The API looks for an earlier
 * request with the same key before it refuses with 404 or 409. Other failures say nothing.
 */
function isClearRefusal(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    ([404, 409].includes(error.status) || error.code === "GROUP_TOO_LARGE")
  );
}

/** No answer, or one that doesn't say whether the request was saved. */
function isUnclear(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 0 || error.status >= 500);
}

interface Problem {
  text: string;
  toBookings?: boolean;
}

const FIELDS = [
  "tour_date_id",
  "number_of_travelers",
  "contact_name",
  "contact_email",
  "contact_phone",
  "traveler_note",
] as const;

function BookingForm({
  tour,
  dates,
  user,
  onSend,
  onRefused,
  onPolicyChanged,
  onPriceChanged,
}: {
  tour: Tour;
  dates: TourDate[];
  user: User;
  onSend: () => void;
  /** The API said no, so the places that are left now count again. */
  onRefused: () => void;
  /** The provider chose another policy meanwhile. It is shown before the traveler asks again. */
  onPolicyChanged: (terms: CancellationTerms) => void;
  onPriceChanged: (dateId: string, price: string) => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const wanted = params.get("date");
  const [start] = useState(() => firstDate(dates, wanted));
  const [problem, setProblem] = useState<Problem | null>(
    wanted && !start ? { text: "That date can't be booked any more. Choose another one." } : null,
  );
  // One key until there is a clear answer, whatever is changed in between, so it can't book twice.
  const [attemptKey, setAttemptKey] = useState(() => crypto.randomUUID());

  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(bookingSchema(tour.max_group_size, dates)),
    defaultValues: {
      tour_date_id: start,
      number_of_travelers: "1",
      contact_name: user.name,
      contact_email: user.email,
      contact_phone: user.phone ?? "",
      traveler_note: "",
    },
  });
  const { errors, isSubmitting, isSubmitted } = form.formState;
  const [dateId, typedCount] = useWatch({
    control: form.control,
    name: ["tour_date_id", "number_of_travelers"],
  });
  const date = dates.find(({ id }) => id === dateId);
  const most = Math.min(tour.max_group_size, date?.available_capacity ?? Infinity);

  const track = useTrack();
  useSeen(tour.id, () => ({
    name: "booking_form_opened",
    subjectId: tour.id,
    props: { price: listedPrice(tour) },
  }));
  const count = TRAVELER_COUNT.test(typedCount.trim()) ? Number(typedCount) : null;
  const quoteSeen = useQuoteSeen(tour, date ?? null, count && count <= most ? count : null);

  /** Explains a refusal next to the field it is about, and loads the places that are left now. */
  const explain = (error: unknown, askedFor: string) => {
    // The fields are still locked by the sending button's state in this moment.
    const focus = (field: (typeof FIELDS)[number]) => setTimeout(() => form.setFocus(field));
    const code = error instanceof ApiError ? error.code : null;
    const details = (error instanceof ApiError ? error.details : null) as {
      available?: number;
      max_group_size?: number;
      cancellation_terms?: CancellationTerms;
      price_per_person?: string;
    } | null;
    const refuse = (field: "tour_date_id" | "number_of_travelers", message: string) => {
      form.setError(field, { type: "server", message });
      focus(field);
      void queryClient.invalidateQueries({ queryKey: ["tours"] });
    };

    if (isUnclear(error)) {
      setProblem({
        text: "We don't know if your request arrived, because the server didn't answer. Send it again: you won't be booked twice.",
      });
      return;
    }
    switch (code) {
      case "IDEMPOTENCY_CONFLICT":
        setProblem({
          text: "Your earlier request did arrive, with the details you had then. This changed one was not sent. Look at the earlier one first.",
          toBookings: true,
        });
        void queryClient.invalidateQueries({ queryKey: ["bookings"] });
        void queryClient.invalidateQueries({ queryKey: ["tours"] });
        return;
      case "INSUFFICIENT_CAPACITY": {
        const left = details?.available ?? 0;
        refuse(left > 0 ? "number_of_travelers" : "tour_date_id", placesMessage(left));
        return;
      }
      case "GROUP_TOO_LARGE":
        refuse("number_of_travelers", groupMessage(details?.max_group_size ?? tour.max_group_size));
        return;
      case "TOUR_DATE_UNAVAILABLE":
      case "NOT_FOUND":
        refuse("tour_date_id", "This date can't be booked any more. Choose another one.");
        return;
      case "CANCELLATION_POLICY_CHANGED": {
        const terms = details?.cancellation_terms;
        if (terms) onPolicyChanged(terms);
        setProblem({
          text: `Your request was not sent, because the provider has changed the cancellation policy${terms ? ` to "${terms.name}"` : ""}. Read it below, then send your request again.`,
        });
        void queryClient.invalidateQueries({ queryKey: ["tours"] });
        return;
      }
      case "PRICE_CHANGED": {
        const price = details?.price_per_person;
        if (price) onPriceChanged(askedFor, price);
        setProblem({
          text: "Your request was not sent, because the price of this date has changed. Look at the new price, then send your request again.",
        });
        void queryClient.invalidateQueries({ queryKey: ["tours"] });
        return;
      }
      case "DATE_ALREADY_REQUESTED":
        setProblem({
          text: "You already have a request for this date. Wait for the answer, or cancel it first if you want to change it.",
          toBookings: true,
        });
        return;
      case "TOO_MANY_OPEN_REQUESTS":
        setProblem({
          text: "You have too many requests waiting for an answer or a payment. Wait for an answer, pay, or cancel one first.",
          toBookings: true,
        });
        return;
      default: {
        const text = applyApiError(error, form.setError, FIELDS);
        setProblem(text ? { text } : null);
        const refused = error instanceof ApiError ? error.fieldProblems : [];
        const first = FIELDS.find((name) => refused.some(({ field }) => field === name));
        if (first) focus(first);
      }
    }
  };

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    const price = priceOf(
      tour,
      dates.find(({ id }) => id === values.tour_date_id),
    );
    const body: BookingInput = {
      tour_id: tour.id,
      ...values,
      cancellation_policy_id: tour.cancellation_terms?.policy_id,
      price_per_person: price,
    };
    onSend();
    const choice = { item_id: values.tour_date_id, group: values.number_of_travelers };
    quoteSeen(choice.item_id, choice.group);
    try {
      const booking = await createBooking(body, attemptKey);
      track({
        name: "booking_sent",
        subjectId: tour.id,
        props: { ...choice, price },
      });
      keepBooking(queryClient, booking);
      // Going back from the confirmation leads to the tour, not to a form that was already sent.
      await navigate(confirmationPath(booking.id), { replace: true });
    } catch (error) {
      const reason = refusalReason(error);
      if (reason)
        track({ name: "booking_refused", subjectId: tour.id, props: { ...choice, reason } });
      if (isClearRefusal(error)) {
        setAttemptKey(crypto.randomUUID());
        // The form stays to explain an earlier request that took the last places itself.
        if (error instanceof ApiError && error.code !== "IDEMPOTENCY_CONFLICT") onRefused();
      }
      explain(error, values.tour_date_id);
    }
  });

  return (
    <form
      onSubmit={onSubmit}
      noValidate
      className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_20rem]"
    >
      <div className="grid min-w-0 gap-6">
        <Card className="grid gap-4 p-5 sm:p-6">
          <h2 className="text-lg font-semibold">Your trip</h2>
          <FormField label="Date" error={errors.tour_date_id?.message}>
            <DateSelect
              tour={tour}
              dates={dates}
              {...form.register("tour_date_id", {
                // Another date can have room for the same group.
                onChange: () => {
                  if (isSubmitted) void form.trigger("number_of_travelers");
                },
              })}
            />
          </FormField>
          <FormField
            label="Travelers"
            hint={groupMessage(tour.max_group_size)}
            error={errors.number_of_travelers?.message}
          >
            <Stepper
              typed={typedCount}
              most={most}
              fewerLabel="One traveler fewer"
              moreLabel="One more traveler"
              onStep={(next) =>
                form.setValue("number_of_travelers", String(next), {
                  shouldDirty: true,
                  shouldValidate: isSubmitted,
                })
              }
              {...form.register("number_of_travelers")}
            />
          </FormField>
        </Card>
        <Card className="grid gap-4 p-5 sm:p-6">
          <div>
            <h2 className="text-lg font-semibold">Contact details</h2>
            <p className="mt-0.5 text-sm text-muted-foreground">
              The provider sees your name now, and your email and phone once your booking is
              confirmed.
            </p>
          </div>
          <FormField label="Full name" error={errors.contact_name?.message}>
            <Input autoComplete="name" {...form.register("contact_name")} />
          </FormField>
          <div className="grid items-start gap-4 sm:grid-cols-2">
            <FormField label="Email" error={errors.contact_email?.message}>
              <Input type="email" autoComplete="email" {...form.register("contact_email")} />
            </FormField>
            <FormField label="Phone" optional error={errors.contact_phone?.message}>
              <Input type="tel" autoComplete="tel" {...form.register("contact_phone")} />
            </FormField>
          </div>
          <FormField
            label="Note for the provider"
            optional
            hint="For example diets, children or a hotel pickup."
            error={errors.traveler_note?.message}
          >
            <Textarea rows={3} {...form.register("traveler_note")} />
          </FormField>
        </Card>
      </div>
      <BookingSummary tour={tour} date={date ?? null} dates={dates} typedCount={typedCount}>
        {/* Next to the button, so it is on screen on a phone too. */}
        {problem ? (
          <Alert tone="danger">
            <p>{problem.text}</p>
            {problem.toBookings ? (
              <Link to={bookingsPath()} className="font-semibold underline">
                See my bookings
              </Link>
            ) : null}
          </Alert>
        ) : null}
        <Button type="submit" size="lg" loading={isSubmitting} className="w-full">
          Send request
        </Button>
      </BookingSummary>
    </form>
  );
}

function DateSelect({
  tour,
  dates,
  ...select
}: { tour: Tour; dates: TourDate[] } & Omit<React.ComponentProps<typeof Select>, "children">) {
  const differ = pricesDiffer(tour, dates);
  return (
    <Select {...select}>
      <option value="">Choose a date</option>
      {dates.map((item) => {
        const { id, date, starts_at, time_zone, available_capacity: places } = item;
        const price = differ ? `, ${formatPrice(priceOf(tour, item), tour.currency)}` : "";
        return (
          <option key={id} value={id} disabled={places <= 0}>
            {`${formatDate(date)}, ${formatClock(starts_at, time_zone)}${price} (${formatPlaces(places).toLowerCase()})`}
          </option>
        );
      })}
    </Select>
  );
}
