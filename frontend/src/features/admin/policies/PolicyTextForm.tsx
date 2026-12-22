import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import type { z } from "zod";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import type { CancellationPolicy } from "@/features/cancellation/terms";

import { updatePolicy } from "../api";
import { explainRefusal } from "./refusal";
import { TextFields } from "./TextFields";
import { textSchema } from "./schema";

type Text = z.infer<typeof textSchema>;

/** Corrects the words. The rules of a policy never change. */
export function PolicyTextForm({
  policy,
  onSending,
  onSaved,
}: {
  policy: CancellationPolicy;
  onSending: (sending: boolean) => void;
  onSaved: () => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<Text>({
    resolver: zodResolver(textSchema),
    defaultValues: { name: policy.name, description: policy.description },
  });
  const { errors, isDirty, dirtyFields, isSubmitting } = form.formState;

  const onSubmit = form.handleSubmit(async ({ name, description }) => {
    setProblem(null);
    onSending(true);
    try {
      // Only what changed, so it can't undo a change somebody else made meanwhile.
      await updatePolicy(policy.id, {
        ...(dirtyFields.name ? { name } : {}),
        ...(dirtyFields.description ? { description } : {}),
      });
      onSaved();
    } catch (error) {
      setProblem(explainRefusal(error, form.setError));
    } finally {
      onSending(false);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <TextFields
        name={form.register("name")}
        description={form.register("description")}
        errors={errors}
      />
      <div className="flex justify-end">
        <Button type="submit" loading={isSubmitting} disabled={!isDirty}>
          Save changes
        </Button>
      </div>
    </form>
  );
}
