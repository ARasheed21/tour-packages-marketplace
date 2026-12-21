import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Laptop } from "lucide-react";

import { errorMessage } from "@/api/errors";
import { endOtherSessions, endSession, getSessions, type SignInSession } from "@/auth/api";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

const SESSIONS_KEY = ["auth", "sessions"] as const;

const when = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });
const METHOD: Record<SignInSession["auth_method"], string> = {
  password: "Password",
  google: "Google",
};

/** "Where you're signed in": every device, with a way to sign each one out. */
export function Sessions() {
  const client = useQueryClient();
  const query = useQuery({ queryKey: SESSIONS_KEY, queryFn: getSessions });
  const refresh = () => client.invalidateQueries({ queryKey: SESSIONS_KEY });
  const end = useMutation({
    mutationFn: (session: SignInSession) => endSession(session.id, session.current),
    onSuccess: refresh,
  });
  const endOthers = useMutation({ mutationFn: endOtherSessions, onSuccess: refresh });
  const error = end.error ?? endOthers.error;
  const items = query.data?.items ?? [];
  const others = items.filter((s) => !s.current).length;

  return (
    <Card className="p-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Where you&apos;re signed in</h2>
          <p className="mt-1 text-sm text-muted-foreground">
            Don&apos;t recognise one? Sign it out, then change your password.
          </p>
        </div>
        {others > 0 ? (
          <Button
            variant="outline"
            size="sm"
            loading={endOthers.isPending}
            onClick={() => endOthers.mutate()}
          >
            Sign out everywhere else
          </Button>
        ) : null}
      </div>
      {error ? (
        <Alert tone="danger" className="mt-4">
          {errorMessage(error)}
        </Alert>
      ) : null}
      {query.isPending ? (
        <p role="status" className="mt-4 text-sm text-muted-foreground">
          Loading…
        </p>
      ) : query.isError ? (
        <Alert tone="danger" className="mt-4">
          {errorMessage(query.error)}
        </Alert>
      ) : (
        <ul className="mt-4 divide-y divide-border">
          {items.map((session) => (
            <li key={session.id} className="flex items-center gap-3 py-3">
              <Laptop className="size-5 shrink-0 text-muted-foreground" aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium text-foreground">
                  {session.user_agent_summary ?? "Unknown device"}{" "}
                  {session.current ? (
                    <Badge look={{ Icon: CheckCircle2, tone: "success" }}>This device</Badge>
                  ) : null}
                </p>
                <p className="text-xs text-muted-foreground">
                  {METHOD[session.auth_method]} · last active{" "}
                  {when.format(new Date(session.last_used_at))}
                  {session.ip_prefix ? ` · near ${session.ip_prefix}` : ""}
                </p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                loading={end.isPending && end.variables.id === session.id}
                onClick={() => end.mutate(session)}
              >
                Sign out
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
