import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError, errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { optionalText } from "@/features/auth/schemas";
import { applyApiError } from "@/lib/form-errors";

import { COUNTRIES } from "./countries";
import type { Entry, EntryChanges, Kind } from "./kinds";

/** Which input an error of the API belongs to. */
const FIELD_OF: Record<string, "name" | "slug"> = {
  NAME_TAKEN: "name",
  SLUG_TAKEN: "slug",
  INVALID_SLUG: "slug",
};

function schemaFor(kind: Kind, isNew: boolean) {
  return z.object({
    name: z
      .string()
      .trim()
      .min(1, "Enter a name.")
      .max(kind.nameMax, `Use at most ${kind.nameMax} characters.`),
    country_code: z.string().refine((code) => !kind.hasCountry || code !== "", "Choose a country."),
    slug: z
      .string()
      .trim()
      .max(80, "Use at most 80 characters.")
      .refine((slug) => slug !== "" || isNew, "Enter a web address.")
      .refine(
        (slug) => slug === "" || /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug),
        "Use small letters, digits and single dashes, such as nile-cruises.",
      )
      .transform((slug) => slug || null),
    description: optionalText(2000),
  });
}
type FormInput = z.input<ReturnType<typeof schemaFor>>;
type FormOutput = z.output<ReturnType<typeof schemaFor>>;

/** A new category or destination, or the one given. */
export function EntryForm({
  kind,
  entry,
  onSending,
  onSaved,
}: {
  kind: Kind;
  entry: Entry | null;
  onSending: (sending: boolean) => void;
  onSaved: () => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  const form = useForm<FormInput, unknown, FormOutput>({
    resolver: zodResolver(schemaFor(kind, entry === null)),
    defaultValues: {
      name: entry?.name ?? "",
      country_code: entry?.country_code ?? "",
      slug: entry?.slug ?? "",
      description: entry?.description ?? "",
    },
  });
  const { errors, isDirty, dirtyFields, isSubmitting } = form.formState;
  const fields = [
    "name",
    ...(kind.hasCountry ? (["country_code"] as const) : []),
    "slug",
    "description",
  ] as const;

  const onSubmit = form.handleSubmit(async (values) => {
    setProblem(null);
    onSending(true);
    try {
      // Only what changed, so it can't undo a change somebody else made meanwhile.
      const sent = entry ? fields.filter((name) => dirtyFields[name]) : fields;
      const changes = Object.fromEntries(sent.map((name) => [name, values[name]])) as EntryChanges;
      await kind.save(entry?.id ?? null, changes);
      onSaved();
    } catch (error) {
      const field = error instanceof ApiError ? FIELD_OF[error.code] : undefined;
      if (field) form.setError(field, { message: errorMessage(error) }, { shouldFocus: true });
      else setProblem(applyApiError(error, form.setError, fields));
    } finally {
      onSending(false);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      <FormField label="Name" error={errors.name?.message}>
        <Input autoComplete="off" {...form.register("name")} />
      </FormField>
      {kind.hasCountry ? (
        <FormField label="Country" error={errors.country_code?.message}>
          <Select {...form.register("country_code")}>
            <option value="">Choose a country</option>
            {COUNTRIES.map(([code, name]) => (
              <option key={code} value={code}>
                {name}
              </option>
            ))}
          </Select>
        </FormField>
      ) : null}
      <FormField label="Description" optional error={errors.description?.message}>
        <Textarea rows={3} {...form.register("description")} />
      </FormField>
      <FormField
        label="Web address"
        optional={entry === null}
        hint={
          entry
            ? "Links that use the old address stop working when you change it."
            : "Made from the name when you leave this empty."
        }
        error={errors.slug?.message}
      >
        <Input
          autoCapitalize="none"
          autoComplete="off"
          spellCheck={false}
          {...form.register("slug")}
        />
      </FormField>
      <div className="flex justify-end">
        <Button type="submit" loading={isSubmitting} disabled={entry !== null && !isDirty}>
          {entry ? "Save changes" : `Add ${kind.one}`}
        </Button>
      </div>
    </form>
  );
}
