import type { FieldErrors, UseFormRegisterReturn } from "react-hook-form";

import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";

interface Text {
  name: string;
  description: string;
}

export function TextFields({
  name,
  description,
  errors,
}: {
  name: UseFormRegisterReturn;
  description: UseFormRegisterReturn;
  errors: FieldErrors<Text>;
}) {
  return (
    <>
      <FormField label="Name" error={errors.name?.message}>
        <Input autoComplete="off" {...name} />
      </FormField>
      <FormField
        label="Description"
        hint="One or two sentences. Travelers read it above the table of penalties."
        error={errors.description?.message}
      >
        <Textarea rows={3} {...description} />
      </FormField>
    </>
  );
}
