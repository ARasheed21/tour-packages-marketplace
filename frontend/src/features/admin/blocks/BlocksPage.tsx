import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldBan } from "lucide-react";
import { useState } from "react";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { EmptyState } from "@/components/ui/states";
import { applyApiError } from "@/lib/form-errors";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import { type Block, BLOCKS_KEY, createBlock, listBlocks, removeBlock } from "./api";

const when = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" });

/** Addresses whose requests are refused, by the website's server and by the API. */
export function BlocksPage() {
  useDocumentTitle("Blocked addresses");
  const client = useQueryClient();
  const query = useQuery({ queryKey: BLOCKS_KEY, queryFn: listBlocks });
  const refresh = () => client.invalidateQueries({ queryKey: BLOCKS_KEY });
  const remove = useMutation({ mutationFn: removeBlock, onSuccess: refresh });

  return (
    <DashboardShell
      title="Blocked addresses"
      description="Requests from these addresses are refused. A change takes up to two minutes to work everywhere. An address that keeps failing to sign in is blocked for an hour by itself."
    >
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="grid content-start gap-4">
          {remove.error ? <Alert tone="danger">{errorMessage(remove.error)}</Alert> : null}
          {query.isPending ? (
            <p role="status" className="text-sm text-muted-foreground">
              Loading…
            </p>
          ) : query.isError ? (
            <Alert tone="danger">{errorMessage(query.error)}</Alert>
          ) : query.data.items.length === 0 ? (
            <EmptyState icon={<ShieldBan />} title="Nobody is blocked">
              Block an address when it scrapes or attacks the website.
            </EmptyState>
          ) : (
            <Card className="divide-y divide-border">
              {query.data.items.map((block) => (
                <BlockRow
                  key={block.id}
                  block={block}
                  removing={remove.isPending && remove.variables === block.id}
                  onRemove={() => remove.mutate(block.id)}
                />
              ))}
            </Card>
          )}
        </div>
        <AddBlock onAdded={() => void refresh()} />
      </div>
    </DashboardShell>
  );
}

function BlockRow({
  block,
  removing,
  onRemove,
}: {
  block: Block;
  removing: boolean;
  onRemove: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-3 p-4">
      <div className="min-w-0 flex-1">
        <p className="text-sm font-medium break-all text-foreground">
          <code>{block.network}</code>
        </p>
        <p className="text-xs break-words text-muted-foreground">
          {block.created_by ? block.reason : "Automatic: too many failed sign-ins"} · since{" "}
          {when.format(new Date(block.created_at))} ·{" "}
          {block.expires_at
            ? `until ${when.format(new Date(block.expires_at))}`
            : "until you remove it"}
        </p>
      </div>
      <Button
        variant="ghost"
        size="sm"
        loading={removing}
        onClick={onRemove}
        aria-label={`Unblock ${block.network}`}
      >
        Unblock
      </Button>
    </div>
  );
}

function AddBlock({ onAdded }: { onAdded: () => void }) {
  const [network, setNetwork] = useState("");
  const [reason, setReason] = useState("");
  const [hours, setHours] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [networkProblem, setNetworkProblem] = useState<string | undefined>();
  const create = useMutation({
    mutationFn: createBlock,
    onSuccess: () => {
      setNetwork("");
      setReason("");
      setHours("");
      onAdded();
    },
    onError: (error) => {
      const message = applyApiError<{ network: string }>(
        error,
        () => setNetworkProblem("Enter an address or a network, such as 203.0.113.0/24."),
        ["network"],
      );
      setProblem(message);
    },
  });

  const submit = (event: { preventDefault: () => void }) => {
    event.preventDefault();
    setProblem(null);
    setNetworkProblem(undefined);
    if (!network.trim()) return setNetworkProblem("Enter the address to block.");
    if (!reason.trim()) return setProblem("Say why, for whoever reads this list later.");
    const lasts = hours.trim() ? Number(hours) : null;
    if (lasts !== null && !(Number.isInteger(lasts) && lasts >= 1 && lasts <= 8760)) {
      return setProblem("Hours must be a whole number from 1 to 8760, or empty.");
    }
    create.mutate({
      network: network.trim(),
      reason: reason.trim(),
      expires_at: lasts === null ? null : new Date(Date.now() + lasts * 3_600_000).toISOString(),
    });
  };

  return (
    <Card className="h-fit p-6">
      <h2 className="mb-4 text-lg font-semibold">Block an address</h2>
      <form onSubmit={submit} noValidate className="grid gap-4">
        {problem ? <Alert tone="danger">{problem}</Alert> : null}
        <FormField
          label="Address or network"
          hint="Such as 203.0.113.7 or 203.0.113.0/24."
          error={networkProblem}
        >
          <Input
            value={network}
            maxLength={64}
            autoComplete="off"
            onChange={(e) => setNetwork(e.target.value)}
          />
        </FormField>
        <FormField label="Reason">
          <Input value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} />
        </FormField>
        <FormField label="For how many hours" optional hint="Empty: until you remove it.">
          <Input inputMode="numeric" value={hours} onChange={(e) => setHours(e.target.value)} />
        </FormField>
        <Button type="submit" loading={create.isPending}>
          Block
        </Button>
      </form>
    </Card>
  );
}
