import { Search, X } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";

import { readFilterDay, useFilters } from "../use-filters";

/** The filters that are typed or chosen, under the tabs of a `ListPanel`. */
export function FilterBar({ children }: { children: ReactNode }) {
  return <div className="flex flex-wrap items-end gap-3 px-4 pt-4 sm:px-5">{children}</div>;
}

export function SearchBox({ label, placeholder }: { label: string; placeholder: string }) {
  const { text, change } = useFilters();
  const q = text("q") ?? "";
  const [shown, setShown] = useState({ q, typed: q });
  // The address changed elsewhere, such as with "Show all".
  if (shown.q !== q) setShown({ q, typed: q });
  return (
    <form
      role="search"
      className="flex w-full gap-2 sm:max-w-md"
      onSubmit={(event) => {
        event.preventDefault();
        change({ q: shown.typed.trim() });
      }}
    >
      <Input
        type="search"
        value={shown.typed}
        onChange={(event) => setShown({ q, typed: event.target.value })}
        maxLength={100}
        aria-label={label}
        placeholder={placeholder}
      />
      <Button type="submit" variant="outline" className="h-12">
        <Search aria-hidden />
        Search
      </Button>
    </form>
  );
}

export function SelectFilter({
  name,
  label,
  value,
  options,
  all = "All",
  also = {},
}: {
  /** The name in the address. */
  name: string;
  label: string;
  value: string | null;
  options: readonly (readonly [value: string, text: string])[];
  /** What no choice is called. */
  all?: string;
  /** Other filters that a choice changes. */
  also?: Record<string, string | null>;
}) {
  const { change } = useFilters();
  const id = `filter-${name}`;
  return (
    <div className="grid min-w-40 flex-1 gap-1.5 sm:w-44 sm:flex-none">
      <Label htmlFor={id}>{label}</Label>
      <Select
        id={id}
        value={value ?? ""}
        onChange={(event) =>
          change({ ...(event.target.value ? also : {}), [name]: event.target.value })
        }
      >
        <option value="">{all}</option>
        {options.map(([option, text]) => (
          <option key={option} value={option}>
            {text}
          </option>
        ))}
      </Select>
    </div>
  );
}

/** A first and a last day, as `from` and `to` in the address. */
export function DayRange({
  labels: [from, to],
  ...range
}: {
  labels: readonly [from: string, to: string];
  from: string | null;
  to: string | null;
}) {
  return (
    <>
      <DayFilter name="from" label={from} value={range.from} />
      <DayFilter name="to" label={to} value={range.to} />
    </>
  );
}

function DayFilter({ name, label, value }: { name: string; label: string; value: string | null }) {
  const { change } = useFilters();
  const [shown, setShown] = useState({ value, typed: value ?? "" });
  // The address changed elsewhere, such as with "Show all".
  if (shown.value !== value) setShown({ value, typed: value ?? "" });
  const apply = (typed: string) => {
    const day = readFilterDay(typed);
    if (day !== value) change({ [name]: day });
  };
  const id = `filter-${name}`;
  return (
    <div className="grid min-w-40 flex-1 gap-1.5 sm:w-44 sm:flex-none">
      <Label htmlFor={id}>{label}</Label>
      <Input
        id={id}
        type="date"
        value={shown.typed}
        onChange={(event) => {
          const typed = event.target.value;
          setShown({ value, typed });
          // While somebody types 2026, the year is 0002, 0020 and 0202 on the way.
          if (readFilterDay(typed)) apply(typed);
        }}
        // An empty field can be a date that is half typed, so it counts only when it is left.
        onBlur={() => apply(shown.typed)}
      />
    </div>
  );
}

/** The one thing somebody came here for from another page, and the way out of it. */
export function NarrowedTo({ to, children }: { to: string; children: string }) {
  return (
    <p className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-button bg-primary-soft px-4 py-2.5 text-sm">
      <span className="font-medium wrap-anywhere">{children}</span>
      <Link
        to={to}
        className="inline-flex items-center gap-1 rounded-control font-semibold text-primary underline-offset-4 hover:underline"
      >
        <X className="size-4" aria-hidden />
        Show all
      </Link>
    </p>
  );
}
