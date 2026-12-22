import type { UseFormSetError } from "react-hook-form";

import { ApiError, errorMessage } from "@/api/errors";
import { applyApiError } from "@/lib/form-errors";

interface Text {
  name: string;
  description: string;
}

/** Puts a refusal next to its field, or returns the text for the top of the form. */
export function explainRefusal(error: unknown, setError: UseFormSetError<Text>): string | null {
  if (error instanceof ApiError && error.code === "NAME_TAKEN") {
    setError("name", { type: "server", message: errorMessage(error) }, { shouldFocus: true });
    return null;
  }
  return applyApiError<Text>(error, setError, ["name", "description"]);
}
