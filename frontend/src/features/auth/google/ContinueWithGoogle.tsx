import { useState } from "react";

import { errorMessage } from "@/api/errors";
import { signInWithGoogle } from "@/auth/api";
import { Alert } from "@/components/ui/alert";

import { GoogleButton } from "./GoogleButton";

/** "Continue with Google" on the log in and register pages, with "or" under it. */
export function ContinueWithGoogle({ context }: { context: "signin" | "signup" }) {
  const [error, setError] = useState<string | null>(null);
  const [available, setAvailable] = useState(true);

  const onCredential = async (credential: string) => {
    setError(null);
    try {
      // On success the session changes and the page guard sends the person on.
      await signInWithGoogle(credential);
    } catch (problem) {
      setError(errorMessage(problem));
    }
  };

  if (!available) return null;
  return (
    <div className="grid gap-4">
      {error ? <Alert tone="danger">{error}</Alert> : null}
      <GoogleButton
        onCredential={onCredential}
        context={context}
        text={context === "signup" ? "signup_with" : "continue_with"}
        onUnavailable={() => setAvailable(false)}
      />
      <div className="flex items-center gap-3 text-xs text-muted-foreground" aria-hidden>
        <span className="h-px flex-1 bg-border" />
        or
        <span className="h-px flex-1 bg-border" />
      </div>
    </div>
  );
}
