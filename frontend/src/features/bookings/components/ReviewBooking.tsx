import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { Star } from "lucide-react";
import { useId, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import type { z } from "zod";

import { ApiError } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Textarea } from "@/components/ui/input";
import { Stars } from "@/features/tours/components/Rating";
import { cn } from "@/lib/cn";
import { applyApiError } from "@/lib/form-errors";

import { type Booking, bookingQuery, keepBooking, reviewBooking } from "../api";
import { reviewSchema } from "../schemas";

type Input = z.input<typeof reviewSchema>;
type Output = z.output<typeof reviewSchema>;

const WORDS = ["Poor", "Fair", "Good", "Very good", "Excellent"];

/** The traveler's review of a completed booking, or the form to write it. */
export function ReviewBooking({ booking, onSent }: { booking: Booking; onSent: () => void }) {
  return booking.review ? (
    <MyReview review={booking.review} />
  ) : (
    <ReviewForm booking={booking} onSent={onSent} />
  );
}

function MyReview({ review }: { review: NonNullable<Booking["review"]> }) {
  return (
    <div className="grid justify-items-start gap-2">
      <Stars rating={review.rating} />
      {review.comment ? (
        <p className="max-w-prose text-sm leading-relaxed wrap-anywhere whitespace-pre-line">
          {review.comment}
        </p>
      ) : null}
      {review.status === "hidden" ? (
        <p className="text-sm text-muted-foreground">
          Our team has hidden this review, so other people can't see it.
        </p>
      ) : null}
    </div>
  );
}

function ReviewForm({ booking, onSent }: { booking: Booking; onSent: () => void }) {
  const queryClient = useQueryClient();
  const [problem, setProblem] = useState<string | null>(null);
  const errorId = useId();
  const form = useForm<Input, unknown, Output>({
    resolver: zodResolver(reviewSchema),
    defaultValues: { rating: "", comment: "" },
  });
  const { errors, isSubmitting } = form.formState;
  const rating = Number(useWatch({ control: form.control, name: "rating" }));

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    try {
      const review = await reviewBooking(booking.id, values);
      keepBooking(queryClient, { ...booking, review });
      onSent();
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["rating", "comment"]));
      if (error instanceof ApiError && error.status === 409) {
        void queryClient.invalidateQueries({ queryKey: bookingQuery(booking.id).queryKey });
      }
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <fieldset aria-describedby={errors.rating ? errorId : undefined}>
        <legend className="text-sm font-medium">Your rating</legend>
        <div className="mt-1 flex flex-wrap items-center gap-x-3">
          <div className="-ml-1.5 flex">
            {WORDS.map((word, index) => {
              const value = index + 1;
              return (
                <label
                  key={word}
                  className="relative cursor-pointer rounded-control p-1.5 has-focus-visible:outline-2 has-focus-visible:outline-ring"
                >
                  <input
                    type="radio"
                    value={String(value)}
                    aria-label={`${value} ${value === 1 ? "star" : "stars"}, ${word.toLowerCase()}`}
                    className="sr-only"
                    {...form.register("rating")}
                  />
                  <Star
                    aria-hidden
                    strokeWidth={1.5}
                    className={cn(
                      "size-8 transition-colors",
                      value <= rating ? "fill-star text-star" : "text-muted-foreground",
                    )}
                  />
                </label>
              );
            })}
          </div>
          <span aria-hidden className="text-sm font-medium">
            {WORDS[rating - 1]}
          </span>
        </div>
        {errors.rating ? (
          <p id={errorId} className="mt-1 text-xs font-medium text-danger">
            {errors.rating.message}
          </p>
        ) : null}
      </fieldset>
      <FormField
        label="Comment"
        optional
        hint="Shown with your first name and last initial. You can't change a review later."
        error={errors.comment?.message}
      >
        <Textarea rows={4} {...form.register("comment")} />
      </FormField>
      <div>
        <Button type="submit" loading={isSubmitting}>
          Send review
        </Button>
      </div>
    </form>
  );
}
