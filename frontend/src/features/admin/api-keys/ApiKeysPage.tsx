import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, KeyRound } from "lucide-react";
import { useState } from "react";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { EmptyState } from "@/components/ui/states";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  API_KEYS_KEY,
  type ApiKey,
  type ApiKeyCreated,
  createApiKey,
  listApiKeys,
  revokeApiKey,
  type Scope,
} from "./api";

const SCOPES: { value: Scope; label: string; hint: string }[] = [
  { value: "jobs:run", label: "Run scheduled jobs", hint: "POST /internal/tick" },
  { value: "metrics:read", label: "Read metrics", hint: "GET /metrics" },
  { value: "edge:config", label: "Edge configuration", hint: "For the website's server" },
];

const when = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

/** Keys for machines: the scheduled jobs, a metrics scraper. Not for people. */
export function ApiKeysPage() {
  useDocumentTitle("API keys");
  const client = useQueryClient();
  const query = useQuery({ queryKey: API_KEYS_KEY, queryFn: listApiKeys });
  const [created, setCreated] = useState<ApiKeyCreated | null>(null);
  const refresh = () => client.invalidateQueries({ queryKey: API_KEYS_KEY });
  const revoke = useMutation({ mutationFn: revokeApiKey, onSuccess: refresh });

  return (
    <DashboardShell
      title="API keys"
      description="Keys let machines call the API, such as the scheduled jobs. Each can do only what its scopes allow."
    >
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="grid content-start gap-4">
          {created ? <NewKey created={created} onDone={() => setCreated(null)} /> : null}
          {revoke.error ? <Alert tone="danger">{errorMessage(revoke.error)}</Alert> : null}
          {query.isPending ? (
            <p role="status" className="text-sm text-muted-foreground">
              Loading…
            </p>
          ) : query.isError ? (
            <Alert tone="danger">{errorMessage(query.error)}</Alert>
          ) : query.data.items.length === 0 ? (
            <EmptyState icon={<KeyRound />} title="No API keys yet">
              Create one for each machine, so you can revoke it alone.
            </EmptyState>
          ) : (
            <Card className="divide-y divide-border">
              {query.data.items.map((key) => (
                <KeyRow
                  key={key.id}
                  apiKey={key}
                  revoking={revoke.isPending && revoke.variables === key.id}
                  onRevoke={() => revoke.mutate(key.id)}
                />
              ))}
            </Card>
          )}
        </div>
        <CreateKey
          onCreated={(key) => {
            setCreated(key);
            void refresh();
          }}
        />
      </div>
    </DashboardShell>
  );
}

function KeyRow({
  apiKey,
  revoking,
  onRevoke,
}: {
  apiKey: ApiKey;
  revoking: boolean;
  onRevoke: () => void;
}) {
  const revoked = apiKey.revoked_at !== null;
  const expired = apiKey.expires_at !== null && new Date(apiKey.expires_at) <= new Date();
  return (
    <div className="flex flex-wrap items-center gap-3 p-4">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium text-foreground">
          {apiKey.name}{" "}
          <code className="text-xs text-muted-foreground">tpm_…_{apiKey.prefix}_…</code>
        </p>
        <p className="text-xs text-muted-foreground">
          {apiKey.scopes.join(", ")} · created {when.format(new Date(apiKey.created_at))} ·{" "}
          {apiKey.last_used_at
            ? `last used ${when.format(new Date(apiKey.last_used_at))}`
            : "never used"}
          {apiKey.expires_at ? ` · expires ${when.format(new Date(apiKey.expires_at))}` : ""}
        </p>
      </div>
      {revoked ? (
        <span className="text-xs font-semibold text-danger">Revoked</span>
      ) : expired ? (
        <span className="text-xs font-semibold text-muted-foreground">Expired</span>
      ) : (
        <Button variant="ghost" size="sm" loading={revoking} onClick={onRevoke}>
          Revoke
        </Button>
      )}
    </div>
  );
}

function NewKey({ created, onDone }: { created: ApiKeyCreated; onDone: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Alert tone="success">
      <div className="grid min-w-0 gap-2">
        <p className="font-semibold">Copy the key for &ldquo;{created.name}&rdquo; now</p>
        <p>It is shown only this once. We keep only a fingerprint of it.</p>
        <code className="rounded-button bg-surface p-2 text-xs break-all" data-testid="new-key">
          {created.key}
        </code>
        <div className="flex gap-2">
          <Button
            size="sm"
            onClick={async () => {
              await navigator.clipboard.writeText(created.key);
              setCopied(true);
            }}
          >
            {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button size="sm" variant="ghost" onClick={onDone}>
            Done
          </Button>
        </div>
      </div>
    </Alert>
  );
}

function CreateKey({ onCreated }: { onCreated: (key: ApiKeyCreated) => void }) {
  const [name, setName] = useState("");
  const [scopes, setScopes] = useState<Scope[]>([]);
  const [days, setDays] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const create = useMutation({
    mutationFn: createApiKey,
    onSuccess: (key) => {
      setName("");
      setScopes([]);
      setDays("");
      onCreated(key);
    },
  });

  const submit = (event: { preventDefault: () => void }) => {
    event.preventDefault();
    setProblem(null);
    if (!name.trim()) return setProblem("Give the key a name, such as the machine that uses it.");
    if (scopes.length === 0) return setProblem("Choose at least one thing the key may do.");
    const expires = days.trim() ? Number(days) : null;
    if (expires !== null && !(Number.isInteger(expires) && expires >= 1 && expires <= 3650)) {
      return setProblem("Days must be a whole number from 1 to 3650, or empty.");
    }
    create.mutate({ name: name.trim(), scopes, expires_in_days: expires });
  };

  return (
    <Card className="h-fit p-6">
      <h2 className="mb-4 text-lg font-semibold">New key</h2>
      <form onSubmit={submit} noValidate className="grid gap-4">
        {problem || create.error ? (
          <Alert tone="danger">{problem ?? errorMessage(create.error)}</Alert>
        ) : null}
        <FormField label="Name" hint="Such as “GitHub scheduled jobs”.">
          <Input value={name} maxLength={100} onChange={(e) => setName(e.target.value)} />
        </FormField>
        <fieldset className="grid gap-2">
          <legend className="mb-1 text-sm font-medium text-foreground">What it may do</legend>
          {SCOPES.map((scope) => (
            <label key={scope.value} className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={scopes.includes(scope.value)}
                onChange={(e) =>
                  setScopes((now) =>
                    e.target.checked ? [...now, scope.value] : now.filter((s) => s !== scope.value),
                  )
                }
              />
              <span>
                {scope.label}
                <span className="block text-xs text-muted-foreground">{scope.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
        <FormField label="Expires after (days)" optional hint="Empty: until you revoke it.">
          <Input inputMode="numeric" value={days} onChange={(e) => setDays(e.target.value)} />
        </FormField>
        <Button type="submit" loading={create.isPending}>
          Create key
        </Button>
      </form>
    </Card>
  );
}
