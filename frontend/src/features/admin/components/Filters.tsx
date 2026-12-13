import { Search, X } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { readDay } from "@/lib/format";

import { useFilters } from "../use-filters";

/** The filters that are typed or chosen, in one line above the round ones. */
export function FilterBar({ children }: { children: ReactNode }) {
  return <div className="mb-4 flex flex-wrap items-end gap-3">{children}</div>;
}

export function SearchBox({ label, placeholder }: { label: string; placeholder: string }) {
  const { text, change } = useFilters();
  const q = text("q");
  return (
    <form
      role="search"
      className="flex w-full gap-2 sm:max-w-md"
      onSubmit={(event) => {
        event.preventDefault();
        const typed = new FormData(event.currentTarget).get("q");
        change({ q: typeof typed === "string" ? typed.trim() : null });
      }}
    >
      {/* The key empties the box when the filter is taken away elsewhere on the page. */}
      <Input
        key={q}
        type="search"
        name="q"
        defaultValue={q ?? ""}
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
}: {
  /** The name in the address. */
  name: string;
  label: string;
  value: string | null;
  options: readonly (readonly [value: string, text: string])[];
}) {
  const { change } = useFilters();
  const id = `filter-${name}`;
  return (
    <div className="grid w-44 gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <Select
        id={id}
        value={value ?? ""}
        onChange={(event) => change({ [name]: event.target.value })}
      >
        <option value="">All</option>
        {options.map(([option, text]) => (
          <option key={option} value={option}>
            {text}
          </option>
        ))}
      </Select>
    </div>
  );
}

const DAYS = [
  ["from", "From"],
  ["to", "To"],
] as const;

/** A first and a last day, as `from` and `to` in the address. */
export function DayRange({
  what,
  ...range
}: {
  /** What happened on these days. */
  what: string;
  from: string | null;
  to: string | null;
}) {
  const { change } = useFilters();
  const days = DAYS.map(([name, label]) => (
    <div key={name} className="grid w-44 gap-1.5">
      <Label htmlFor={`filter-${name}`}>{label}</Label>
      <Input
        key={range[name]}
        id={`filter-${name}`}
        type="date"
        defaultValue={range[name] ?? ""}
        // Not while typing: a date passes through years such as 0002 on its way to 2026.
        onBlur={(event) => {
          const typed = readDay(event.target.value);
          if (typed !== range[name]) change({ [name]: typed });
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.currentTarget.blur();
        }}
      />
    </div>
  ));
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm text-muted-foreground">{what}</legend>
      <div className="flex flex-wrap gap-3">{days}</div>
    </fieldset>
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
