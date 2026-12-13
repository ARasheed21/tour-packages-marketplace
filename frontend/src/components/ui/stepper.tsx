import { Minus, Plus } from "lucide-react";
import type { ComponentProps } from "react";

import { Button } from "./button";
import { Input } from "./input";

/** A number to type, with a button on each side for people who would rather tap. */
export function Stepper({
  typed,
  most,
  onStep,
  fewerLabel,
  moreLabel,
  ...input
}: Omit<ComponentProps<"input">, "type" | "className"> & {
  /** What is in the field now. It may not be a number yet. */
  typed: string;
  most: number;
  onStep: (next: number) => void;
  fewerLabel: string;
  moreLabel: string;
}) {
  const count = /^\d+$/.test(typed.trim()) ? Number(typed) : 0;
  return (
    <div className="flex items-center gap-2">
      <Button
        type="button"
        variant="outline"
        size="icon"
        className="size-12"
        aria-label={fewerLabel}
        disabled={count <= 1}
        onClick={() => onStep(Math.min(count - 1, most))}
      >
        <Minus aria-hidden />
      </Button>
      <Input inputMode="numeric" autoComplete="off" className="w-20 text-center" {...input} />
      <Button
        type="button"
        variant="outline"
        size="icon"
        className="size-12"
        aria-label={moreLabel}
        disabled={count >= most}
        onClick={() => onStep(count + 1)}
      >
        <Plus aria-hidden />
      </Button>
    </div>
  );
}
