import { type ReactNode, useId } from "react";

import { Card } from "./card";

/** A titled card. */
export function Section({ title, children }: { title: string; children: ReactNode }) {
  const id = useId();
  return (
    <section aria-labelledby={id}>
      <Card className="p-5 sm:p-6">
        <h2 id={id} className="mb-4 text-lg font-semibold wrap-anywhere">
          {title}
        </h2>
        {children}
      </Card>
    </section>
  );
}

/** What somebody wrote, with who or why above it. */
export function Quote({ title, children }: { title: string; children: string }) {
  return (
    <div className="mt-4 max-w-prose rounded-button bg-surface-muted p-4 text-sm">
      <p className="font-semibold wrap-anywhere">{title}</p>
      <p className="mt-1 leading-relaxed wrap-anywhere whitespace-pre-line">{children}</p>
    </div>
  );
}
