import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { z } from "zod";

import { Alert } from "@/components/ui/alert";
import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";

import { createTour, keepTour } from "../api";
import { ownTourPath, ownToursPath } from "../paths";
import { useCanSell } from "../use-profile";
import { tourTitle } from "./schema";

const schema = z.object({ title: tourTitle });

export function NewTourPage() {
  useDocumentTitle("New tour");
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const canSell = useCanSell();
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm({ resolver: zodResolver(schema), defaultValues: { title: "" } });
  const { errors, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ title }) => {
    setProblem(null);
    try {
      const tour = await createTour(title);
      keepTour(queryClient, tour);
      // Going back leads to the list, not to a form that was already sent.
      await navigate(ownTourPath(tour.id), { replace: true });
    } catch (error) {
      setProblem(applyApiError(error, form.setError, ["title"]));
    }
  });

  return (
    <div className="mx-auto max-w-2xl px-4 py-6 sm:px-6 sm:py-8">
      <BackLink to={ownToursPath()}>My tours</BackLink>
      <h1 className="mt-2 text-[clamp(1.35rem,2.5vw,1.75rem)] leading-[1.3] font-bold">New tour</h1>
      <p className="mt-1 text-muted-foreground">
        Start with the name. Next you add the details, photos and dates.
      </p>
      <Card className="mt-6 p-5 sm:p-6">
        <form onSubmit={onSubmit} noValidate className="grid gap-4">
          {problem ? <Alert tone="danger">{problem}</Alert> : null}
          <FormField
            label="Name of the tour"
            hint="Say what people do and where, such as Sunrise balloon ride over Luxor."
            error={errors.title?.message}
          >
            <Input autoComplete="off" {...form.register("title")} />
          </FormField>
          <div>
            <Button type="submit" loading={isSubmitting} disabled={!canSell}>
              Create draft
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
