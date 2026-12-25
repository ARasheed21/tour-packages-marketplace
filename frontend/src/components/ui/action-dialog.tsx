import { zodResolver } from "@hookform/resolvers/zod";
import { type ComponentProps, type ReactElement, type ReactNode, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { z } from "zod";

import { ApiError } from "@/api/errors";
import { applyApiError } from "@/lib/form-errors";

import { Alert } from "./alert";
import { Button } from "./button";
import { FormField } from "./form-field";
import { Modal } from "./modal";

/** One question inside the window, such as a reason. */
export interface DialogField<T> {
  /** What the API calls it, so its complaints land next to the input. */
  name: string;
  label: string;
  hint?: string;
  optional?: boolean;
  initial?: string;
  schema: z.ZodType<T, string>;
  /** The empty input, such as `<Textarea rows={3} />`. */
  input: ReactElement<Record<string, unknown>>;
}

interface ActionDialogProps<T> {
  /** The button that opens the window, and the one that confirms unless `confirmLabel` is given. */
  label: string;
  confirmLabel?: string;
  /** The look of the button that opens the window. */
  button?: Pick<ComponentProps<typeof Button>, "variant" | "size" | "className" | "aria-label">;
  danger?: boolean;
  title: string;
  description: string;
  /** Closes the window without doing anything. */
  keepLabel?: string;
  /** The same button once the API has refused, when there is nothing left to keep. */
  backLabel?: string;
  /** What the person has to know before they confirm, such as the price of it. It can depend on
   * what is typed in the field. */
  notice?: ReactNode | ((typed: string) => ReactNode);
  field?: DialogField<T>;
  /** Whether the action is possible now. Without it only an open window stays. */
  offered?: boolean;
  /** Does it. The window stays open until this is done, and shows what went wrong. */
  run: (value: T) => Promise<unknown>;
  /** What an error code of the API means for this action, when the usual text doesn't fit. */
  explain?: Readonly<Record<string, string>>;
  /** Refusals after which the same window can try again, because the page then shows what is new. */
  onRetry?: Readonly<Record<string, (error: ApiError) => void>>;
  /** The API said that things have changed. Time to load them again. */
  onRefused?: () => void;
  /** Takes the keyboard focus when something changed, so the button is gone or going. */
  onClosed?: () => void;
}

/**
 * A button and the question it asks first. The page keeps this on screen when the thing changes
 * meanwhile, so that is explained in the open window instead of closing it.
 */
export function ActionDialog<T = string>(props: ActionDialogProps<T>) {
  const { label, button, offered = true, title, description, onClosed } = props;
  const [open, setOpen] = useState(false);
  // Closing the window would not stop an answer that is on its way.
  const [sending, setSending] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const changed = useRef(false);
  return (
    <>
      {offered ? (
        <Button
          type="button"
          variant="outline"
          {...button}
          ref={trigger}
          onClick={() => {
            changed.current = false;
            setOpen(true);
          }}
        >
          {label}
        </Button>
      ) : null}
      <Modal
        open={open}
        onOpenChange={(next) => {
          if (!sending) setOpen(next);
        }}
        onClosed={() => {
          if (onClosed && (changed.current || !trigger.current)) onClosed();
          else trigger.current?.focus();
        }}
        title={title}
        description={description}
      >
        <ActionForm
          {...props}
          onSending={setSending}
          onChanged={() => {
            changed.current = true;
          }}
          onDone={() => setOpen(false)}
        />
      </Modal>
    </>
  );
}

function ActionForm<T>({
  label,
  confirmLabel = label,
  danger = false,
  keepLabel = "Not now",
  backLabel = "Back",
  notice,
  field,
  run,
  explain,
  onRetry,
  onRefused,
  onSending,
  onChanged,
  onDone,
}: ActionDialogProps<T> & {
  onSending: (sending: boolean) => void;
  onChanged: () => void;
  onDone: () => void;
}) {
  const [problem, setProblem] = useState<string | null>(null);
  // The API refused because things moved on, so asking again makes no sense.
  const [refused, setRefused] = useState(false);
  const form = useForm<{ value: string }, unknown, { value: T }>({
    resolver: zodResolver(
      z.object({ value: field?.schema ?? (z.string() as unknown as z.ZodType<T, string>) }),
    ),
    defaultValues: { value: field?.initial ?? "" },
  });
  const { errors, isSubmitting } = form.formState;
  const typed = useWatch({ control: form.control, name: "value" });

  const onSubmit = form.handleSubmit(async ({ value }) => {
    setProblem(null);
    onSending(true);
    try {
      await run(value);
      onChanged();
      onDone();
    } catch (error) {
      const own = error instanceof ApiError ? explain?.[error.code] : undefined;
      setProblem(
        own ??
          applyApiError<Record<string, string>>(
            error,
            (_, reason) => form.setError("value", reason),
            field ? [field.name] : [],
          ),
      );
      const retry = error instanceof ApiError ? onRetry?.[error.code] : undefined;
      if (error instanceof ApiError && retry) {
        retry(error);
        onRefused?.();
      } else if (error instanceof ApiError && [403, 404, 409].includes(error.status)) {
        // With a question to answer differently, such as fewer places, another try can work.
        if (error.code !== "CAPACITY_BELOW_RESERVED") setRefused(true);
        onChanged();
        onRefused?.();
      }
    } finally {
      onSending(false);
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="grid gap-4">
      {problem ? <Alert tone="danger">{problem}</Alert> : null}
      {refused ? null : typeof notice === "function" ? notice(typed) : notice}
      {refused || !field ? null : (
        <FormField
          label={field.label}
          optional={field.optional}
          hint={field.hint}
          error={errors.value?.message}
        >
          {/* FormField adds the id and the hints to the input it is given. */}
          <Registered input={field.input} registration={form.register("value")} />
        </FormField>
      )}
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
        <Button type="button" variant="ghost" disabled={isSubmitting} onClick={onDone}>
          {refused ? backLabel : keepLabel}
        </Button>
        {refused ? null : (
          <Button type="submit" variant={danger ? "danger" : "primary"} loading={isSubmitting}>
            {confirmLabel}
          </Button>
        )}
      </div>
    </form>
  );
}

function Registered({
  input,
  registration,
  ...aria
}: {
  input: ReactElement<Record<string, unknown>>;
  registration: object;
}) {
  const Component = input.type;
  return <Component {...input.props} {...registration} {...aria} />;
}
