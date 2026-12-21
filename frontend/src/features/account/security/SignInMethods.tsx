import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { errorMessage } from "@/api/errors";
import { getIdentities, type Identities, linkGoogle, unlinkGoogle } from "@/auth/api";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { GoogleButton } from "@/features/auth/google/GoogleButton";

const IDENTITIES_KEY = ["auth", "identities"] as const;

const day = new Intl.DateTimeFormat("en", { dateStyle: "medium" });

/** How this person can sign in: the password, Google, or both. */
export function SignInMethods() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: IDENTITIES_KEY, queryFn: getIdentities });
  const save = (value: Identities) => client.setQueryData(IDENTITIES_KEY, value);
  const link = useMutation({ mutationFn: linkGoogle, onSuccess: save });
  const unlink = useMutation({ mutationFn: unlinkGoogle, onSuccess: save });
  const error = link.error ?? unlink.error;

  return (
    <Card className="p-6">
      <h2 className="text-lg font-semibold">Sign-in methods</h2>
      <p className="mt-1 text-sm text-muted-foreground">The ways you can log in to this account.</p>
      {query.isPending ? (
        <p role="status" className="mt-4 text-sm text-muted-foreground">
          Loading…
        </p>
      ) : query.isError ? (
        <Alert tone="danger" className="mt-4">
          {errorMessage(query.error)}
        </Alert>
      ) : (
        <div className="mt-4 grid gap-4">
          {error ? <Alert tone="danger">{errorMessage(error)}</Alert> : null}
          <Method title="Email and password">
            {query.data.has_password ? (
              <span className="text-sm text-muted-foreground">Set</span>
            ) : (
              <Link
                to="/forgot-password"
                className="text-sm font-medium text-primary hover:underline"
              >
                Set a password
              </Link>
            )}
          </Method>
          {query.data.google ? (
            <Method
              title="Google"
              detail={`${query.data.google.email}, connected ${day.format(new Date(query.data.google.linked_at))}`}
            >
              <Button
                variant="ghost"
                size="sm"
                loading={unlink.isPending}
                onClick={() => {
                  link.reset();
                  unlink.mutate();
                }}
              >
                Disconnect
              </Button>
            </Method>
          ) : query.data.google_available ? (
            <div className="grid gap-2">
              <Method title="Google" detail="Not connected. Log in with one click from now on." />
              <GoogleButton
                context="use"
                text="continue_with"
                onCredential={(credential) => {
                  unlink.reset();
                  link.mutate(credential);
                }}
              />
            </div>
          ) : null}
        </div>
      )}
    </Card>
  );
}

function Method({
  title,
  detail,
  children,
}: {
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <div>
        <p className="text-sm font-medium text-foreground">{title}</p>
        {detail ? <p className="text-xs break-all text-muted-foreground">{detail}</p> : null}
      </div>
      {children}
    </div>
  );
}
