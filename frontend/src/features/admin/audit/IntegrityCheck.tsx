import { useEffect, useRef, useState } from "react";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";

import { type AuditVerdict, verifyAudit } from "../api";

type State =
  | { step: "idle" }
  | { step: "running"; checked: number }
  | { step: "done"; checked: number; verdict: AuditVerdict }
  | { step: "failed"; error: unknown };

const count = (n: number) => `${n.toLocaleString("en")} ${n === 1 ? "entry" : "entries"}`;

/** Recomputes the seals of the whole log, a few thousand entries per call. */
export function IntegrityCheck() {
  const [state, setState] = useState<State>({ step: "idle" });
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  async function run() {
    let checked = 0;
    let from: number | null = null;
    setState({ step: "running", checked });
    try {
      for (;;) {
        const verdict = await verifyAudit(from);
        if (!mounted.current) return;
        checked += verdict.checked;
        if (verdict.next_from_seq === null || !verdict.ok) {
          setState({ step: "done", checked, verdict });
          return;
        }
        from = verdict.next_from_seq;
        setState({ step: "running", checked });
      }
    } catch (error) {
      if (mounted.current) setState({ step: "failed", error });
    }
  }

  const running = state.step === "running";
  return (
    <section aria-label="Integrity" className="mb-4 grid gap-3">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button variant="outline" size="sm" onClick={run} disabled={running}>
          {running ? "Checking…" : "Check integrity"}
        </Button>
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {running
            ? `Checked ${count(state.checked)} so far…`
            : "Makes sure no entry was changed or removed since it was sealed."}
        </p>
      </div>
      {state.step === "done" ? <Result checked={state.checked} verdict={state.verdict} /> : null}
      {state.step === "failed" ? (
        <Alert tone="danger">
          <p className="font-semibold">The check couldn't finish.</p>
          <p>{errorMessage(state.error)}</p>
        </Alert>
      ) : null}
    </section>
  );
}

function Result({ checked, verdict }: { checked: number; verdict: AuditVerdict }) {
  if (!verdict.ok) {
    return (
      <Alert tone="danger">
        <p className="font-semibold">{`Entry #${verdict.first_bad_seq} doesn't match its seal.`}</p>
        <p>
          It, or the entry before it, was changed or removed after it was written. The entries
          before it check out. Open “Technical details” on an entry to see its number.
        </p>
      </Alert>
    );
  }
  if (checked === 0) {
    return (
      <Alert>
        <p>
          Nothing is sealed yet. Entries are sealed by the scheduled jobs, every 2 hours, once they
          are a few minutes old.
        </p>
      </Alert>
    );
  }
  return (
    <Alert tone="success">
      <p className="font-semibold">{`All ${count(checked)} check out.`}</p>
      <p>
        {`Up to entry #${verdict.head_seq}. Newer ones are sealed at the next scheduled run. Sign-ins and password resets aren't sealed.`}
      </p>
    </Alert>
  );
}
