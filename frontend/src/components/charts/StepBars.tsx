export interface Step {
  id: string;
  name: string;
  /** Said under the name, such as who takes this step. */
  note?: string;
  value: number;
  /** Next to the number, such as "25%". */
  detail?: string;
}

const number = new Intl.NumberFormat("en-US");

/** Steps that follow each other, each with a bar as long as its number. All of it is text too. */
export function StepBars({ steps }: { steps: readonly Step[] }) {
  const most = Math.max(1, ...steps.map((step) => step.value));
  return (
    <ol className="grid gap-4">
      {steps.map((step) => (
        <li key={step.id}>
          <div className="flex items-baseline justify-between gap-4 text-sm">
            <span>
              {step.name}
              {step.note ? (
                <span className="block text-xs text-muted-foreground">{step.note}</span>
              ) : null}
            </span>
            <span className="shrink-0 text-right">
              <strong className="font-semibold">{number.format(step.value)}</strong>
              {step.detail ? (
                <span className="ml-2 inline-block min-w-10 text-muted-foreground">
                  {step.detail}
                </span>
              ) : null}
            </span>
          </div>
          <svg aria-hidden width="100%" height="12" className="mt-1.5 block">
            <rect width="100%" height="12" rx="4" className="fill-primary-soft" />
            {step.value > 0 ? (
              <rect
                width={`${(step.value / most) * 100}%`}
                height="12"
                rx="4"
                className="fill-primary"
              />
            ) : null}
          </svg>
        </li>
      ))}
    </ol>
  );
}
