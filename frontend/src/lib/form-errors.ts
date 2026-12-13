import type { FieldValues, Path, UseFormSetError } from "react-hook-form";

import { ApiError, errorMessage } from "@/api/errors";

/**
 * Puts the API's per-field problems next to the right inputs, and returns the message for the
 * top of the form (or null when every problem found a field).
 */
export function applyApiError<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly Path<T>[],
): string | null {
  if (error instanceof ApiError && error.code === "VALIDATION_ERROR") {
    const unmatched = error.fieldProblems.filter((problem) => {
      const field = fields.find((name) => name === problem.field);
      if (!field) return true;
      setError(field, { type: "server", message: problem.reason });
      return false;
    });
    return unmatched.length ? errorMessage(error) : null;
  }
  return errorMessage(error);
}
