import { type ReactElement, cloneElement, useId } from "react";

import { cn } from "@/lib/cn";

import { Label } from "./label";

interface FormFieldProps {
  label: string;
  /** The input. It gets the id, and the aria attributes that tie it to the hint and the error. */
  children: ReactElement<Record<string, unknown>>;
  error?: string | undefined;
  hint?: string;
  optional?: boolean;
  className?: string;
}

export function FormField({ label, children, error, hint, optional, className }: FormFieldProps) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;

  return (
    <div className={cn("grid gap-1.5", className)}>
      <Label htmlFor={id}>
        {label}
        {optional ? <span className="font-normal text-muted-foreground"> (optional)</span> : null}
      </Label>
      {cloneElement(children, {
        id,
        "aria-invalid": error ? true : undefined,
        "aria-describedby": describedBy,
      })}
      {hint ? (
        <p id={hintId} className="text-xs text-muted-foreground">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} className="text-xs font-medium text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
