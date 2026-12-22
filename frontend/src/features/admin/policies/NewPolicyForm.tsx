import { zodResolver } from "@hookform/resolvers/zod";
import { Plus, X } from "lucide-react";
import { useState } from "react";
import { useFieldArray, useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { CancellationTerms } from "@/features/cancellation/CancellationTerms";

import { createPolicy } from "../api";
import { MOST_RULES, rulesSchema, textSchema, toRules } from "./schema";
import { explainRefusal } from "./refusal";
import { TextFields } from "./TextFields";

const schema = z.intersection(textSchema, rulesSchema);
type FormInput = z.input<typeof schema>;
type FormOutput = z.output<typeof schema>;

export function NewPolicyForm({
  onSending,
  onSaved,
}: {
  onSending: (sending: boolean) => void;
  onSaved: () => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(schema),
    defaultValues: {
      name: "",
      description: "",
      rules: [{ hours: "24", percent: "0" }],
      last: "100",
    },
  });
  const { fields, append, remove } = useFieldArray({ control: form.control, name: "rules" });
  const { errors, isSubmitting, isSubmitted } = form.formState;
  // One row can make another one right or wrong.
  const checkAll = {
    onChange: () => {
      if (isSubmitted) void form.trigger(["rules", "last"]);
    },
  };

  const onSubmit = form.handleSubmit(async ({ name, description, ...rules }) => {
    setProblem(null);
    onSending(true);
    try {
      await createPolicy({ name, description, rules: toRules(rules) });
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
      <fieldset className="grid gap-3">
        <legend className="mb-1.5 text-sm font-medium">What cancelling costs</legend>
        {fields.map(({ id }, index) => (
          <div
            key={id}
            role="group"
            aria-label={`Period ${index + 1}`}
            className="grid grid-cols-[1fr_1fr_auto] items-start gap-3"
          >
            <FormField label="Until, hours before" error={errors.rules?.[index]?.hours?.message}>
              <Input
                inputMode="numeric"
                autoComplete="off"
                {...form.register(`rules.${index}.hours`, checkAll)}
              />
            </FormField>
            <FormField label="Penalty, %" error={errors.rules?.[index]?.percent?.message}>
              <Input
                inputMode="numeric"
                autoComplete="off"
                {...form.register(`rules.${index}.percent`, checkAll)}
              />
            </FormField>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="mt-7"
              aria-label={`Remove period ${index + 1}`}
              onClick={() => remove(index)}
            >
              <X aria-hidden />
            </Button>
          </div>
        ))}
        {fields.length < MOST_RULES - 1 ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="justify-self-start"
            onClick={() => append({ hours: "", percent: "" })}
          >
            <Plus aria-hidden />
            Add a period
          </Button>
        ) : null}
        <FormField
          label={
            fields.length ? "Penalty after that, until the start, %" : "Penalty until the start, %"
          }
          error={errors.last?.message}
        >
          <Input inputMode="numeric" autoComplete="off" {...form.register("last", checkAll)} />
        </FormField>
      </fieldset>
      <Preview control={form.control} />
      <p className="text-sm text-muted-foreground">
        These periods can't be changed later. For other ones, add a new policy.
      </p>
      <div className="flex justify-end">
        <Button type="submit" loading={isSubmitting}>
          Add policy
        </Button>
      </div>
    </form>
  );
}

/** What travelers will read, while it is typed. */
function Preview({
  control,
}: {
  control: ReturnType<typeof useForm<FormInput, unknown, FormOutput>>["control"];
}) {
  const { name, description, rules, last } = useWatch({ control });
  const checked = rulesSchema.safeParse({ rules, last });
  return (
    <section aria-label="Preview" className="rounded-button bg-surface-muted p-4 text-sm">
      <h3 className="mb-2 font-semibold">What travelers will read</h3>
      {checked.success ? (
        <CancellationTerms
          terms={{
            policy_id: null,
            name: name?.trim() || "Name",
            description: description?.trim() ?? "",
            rules: toRules(checked.data),
          }}
        />
      ) : (
        <p className="text-muted-foreground">
          The table shows here once every period has its hours and a penalty that fits the others.
        </p>
      )}
    </section>
  );
}
