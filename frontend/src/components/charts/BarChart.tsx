import { type KeyboardEvent, type PointerEvent, useId, useState } from "react";

import { cn } from "@/lib/cn";

import { axisTicks } from "./scale";

export interface Bar {
  /** Unique, such as the first day of the bar's week. */
  id: string;
  /** Under the axis, such as "Dec 20". */
  short: string;
  /** In full, when the bar is pointed at. */
  long: string;
  value: number;
}

const HEIGHT = 160;
const TOP = 8;

const number = new Intl.NumberFormat("en-US");
const compact = new Intl.NumberFormat("en-US", { notation: "compact" });

/** How much of its slot a bar fills. Few bars stay thin, many keep a gap between them. */
function thickness(count: number): number {
  if (count <= 8) return 0.3;
  return count <= 31 ? 0.55 : 0.7;
}

/**
 * One number over time. Positions are percentages, so it fits any width without measuring. The
 * page also shows the numbers as a table: this can only be explored one bar at a time.
 */
export function BarChart({
  title,
  bars,
  table = "in the table below",
}: {
  title: string;
  bars: readonly Bar[];
  /** Where the same numbers are as a table. */
  table?: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const id = useId();
  const ticks = axisTicks(Math.max(0, ...bars.map((bar) => bar.value)));
  const top = ticks.at(-1) ?? 1;
  const y = (value: number) => TOP + (1 - value / top) * (HEIGHT - TOP);
  const slot = 100 / bars.length;
  const width = slot * thickness(bars.length);
  const middle = (index: number) => (index + 0.5) * slot;
  const current = active === null ? undefined : bars[active];

  function point(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const index = Math.floor(((event.clientX - box.left) / box.width) * bars.length);
    setActive(Math.min(bars.length - 1, Math.max(0, index)));
  }

  function move(event: KeyboardEvent) {
    const last = bars.length - 1;
    const from = active ?? last;
    const to = {
      ArrowLeft: Math.max(0, from - 1),
      ArrowRight: Math.min(last, from + 1),
      Home: 0,
      End: last,
    }[event.key];
    if (event.key === "Escape") setActive(null);
    if (to === undefined) return;
    event.preventDefault();
    setActive(to);
  }

  // The first, the last and, with room, the one in between.
  const named = new Set([0, Math.floor((bars.length - 1) / 2), bars.length - 1]);
  return (
    <figure>
      <figcaption id={id} className="mb-3 text-sm font-medium">
        {title}
      </figcaption>
      <div className="flex gap-2">
        <div aria-hidden className="relative w-9 shrink-0 text-xs text-muted-foreground">
          {ticks.map((tick) => (
            <span
              key={tick}
              className="absolute right-0 -translate-y-1/2 tabular-nums"
              style={{ top: y(tick) }}
            >
              {tick < 10_000 ? number.format(tick) : compact.format(tick)}
            </span>
          ))}
        </div>
        <div className="min-w-0 flex-1">
          <div
            role="group"
            aria-labelledby={id}
            aria-describedby={`${id}-keys`}
            tabIndex={0}
            className="relative rounded-control focus-visible:outline-2 focus-visible:outline-offset-4"
            onPointerMove={point}
            onPointerDown={point}
            onPointerLeave={() => setActive(null)}
            onKeyDown={move}
            onFocus={(event) => {
              // A click already points at a bar.
              if (event.currentTarget.matches(":focus-visible")) setActive(bars.length - 1);
            }}
            onBlur={() => setActive(null)}
          >
            <svg aria-hidden width="100%" height={HEIGHT} className="block overflow-hidden">
              {ticks.map((tick) => (
                <line
                  key={tick}
                  x1="0"
                  x2="100%"
                  y1={y(tick) - 0.5}
                  y2={y(tick) - 0.5}
                  className={tick === 0 ? "stroke-input" : "stroke-border"}
                />
              ))}
              {bars.map((bar, index) =>
                bar.value > 0 ? (
                  <rect
                    key={bar.id}
                    x={`${middle(index) - width / 2}%`}
                    width={`${width}%`}
                    y={y(bar.value)}
                    // The rounded lower corners are cut off below the baseline.
                    height={HEIGHT - y(bar.value) + 4}
                    rx={bars.length > 31 ? 2 : 4}
                    className={cn(
                      "fill-primary transition-opacity",
                      active !== null && active !== index && "opacity-50",
                    )}
                  />
                ) : null,
              )}
            </svg>
            <div
              aria-live="polite"
              className={cn(
                "pointer-events-none absolute -top-2 z-10 rounded-control bg-surface px-3 py-1.5 text-sm whitespace-nowrap shadow-menu",
                current ? "" : "invisible",
              )}
              // From the left side of the chart it opens to the right, and the other way round.
              style={
                active !== null && active >= bars.length / 2
                  ? { right: `${100 - middle(active)}%` }
                  : { left: `${middle(active ?? 0)}%` }
              }
            >
              {current ? (
                <>
                  <strong className="font-semibold">{number.format(current.value)}</strong>{" "}
                  <span className="text-muted-foreground">{current.long}</span>
                </>
              ) : null}
            </div>
          </div>
          <div aria-hidden className="mt-1.5 flex justify-between text-xs text-muted-foreground">
            {[...named].map((index) => (
              <span key={index}>{bars[index]?.short}</span>
            ))}
          </div>
          <span id={`${id}-keys`} className="sr-only">
            Use the left and right arrow keys to go from bar to bar. The same numbers are {table}.
          </span>
        </div>
      </div>
    </figure>
  );
}
