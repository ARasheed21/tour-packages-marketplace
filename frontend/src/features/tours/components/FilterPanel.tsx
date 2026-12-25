import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { formatMonth, slugLabel } from "@/lib/format";

import { categoriesQuery, destinationsQuery } from "../api";
import { isPrice, LENGTHS, monthOptions, RATINGS, type TourFilters } from "../search";

type Change = (patch: Partial<TourFilters>) => void;

interface Option {
  value: string;
  label: string;
}

/**
 * The chosen value stays in the list even when the API doesn't offer it (any more), so the select
 * never claims that no filter is on.
 */
function FilterSelect({
  label,
  any,
  value,
  options,
  nameOf = slugLabel,
  onChange,
}: {
  label: string;
  any: string;
  value: string | null;
  options: readonly Option[];
  /** The label of a chosen value that is not among the options. */
  nameOf?: (value: string) => string;
  onChange: (value: string | null) => void;
}) {
  const missing = value && !options.some((option) => option.value === value);
  return (
    <FormField label={label}>
      <Select value={value ?? ""} onChange={(event) => onChange(event.target.value || null)}>
        <option value="">{any}</option>
        {missing ? <option value={value}>{nameOf(value)}</option> : null}
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </Select>
    </FormField>
  );
}

/** Two fields that apply when the person leaves them or presses Enter, not on every key. */
function PriceFilter({
  filters,
  onChange,
  formId,
  onApplied,
}: {
  filters: TourFilters;
  onChange: Change;
  formId?: string;
  onApplied?: () => void;
}) {
  const applied = `${filters.minPrice ?? ""}|${filters.maxPrice ?? ""}`;
  const [shown, setShown] = useState(applied);
  const [min, setMin] = useState(filters.minPrice ?? "");
  const [max, setMax] = useState(filters.maxPrice ?? "");
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();

  // The range changed elsewhere: a removed chip, the back button.
  if (shown !== applied) {
    setShown(applied);
    setMin(filters.minPrice ?? "");
    setMax(filters.maxPrice ?? "");
    setError(null);
  }

  /** Returns whether the range was right. */
  const apply = (): boolean => {
    const low = min.trim();
    const high = max.trim();
    if ((low && !isPrice(low)) || (high && !isPrice(high))) {
      setError("Use a number, such as 50.");
      return false;
    }
    if (low && high && Number(high) < Number(low)) {
      setError("The highest price is below the lowest.");
      return false;
    }
    setError(null);
    if (`${low}|${high}` !== applied) onChange({ minPrice: low || null, maxPrice: high || null });
    return true;
  };

  const field = {
    type: "text",
    inputMode: "decimal" as const,
    autoComplete: "off",
    onBlur: () => void apply(),
    "aria-invalid": error ? true : undefined,
    "aria-describedby": error ? errorId : undefined,
  };
  return (
    <form
      id={formId}
      onSubmit={(event) => {
        event.preventDefault();
        if (apply()) onApplied?.();
      }}
    >
      <fieldset>
        <legend className="mb-1.5 text-sm font-medium">Price per person, in US dollars</legend>
        <div className="grid grid-cols-2 gap-2">
          <Input
            {...field}
            aria-label="Lowest price"
            placeholder="From"
            value={min}
            onChange={(event) => setMin(event.target.value)}
          />
          <Input
            {...field}
            aria-label="Highest price"
            placeholder="To"
            value={max}
            onChange={(event) => setMax(event.target.value)}
          />
        </div>
        {error ? (
          <p id={errorId} role="alert" className="mt-1.5 text-xs font-medium text-danger">
            {error}
          </p>
        ) : null}
      </fieldset>
      {/* Two fields need a submit button, or Enter does nothing. */}
      <button type="submit" hidden />
    </form>
  );
}

/** A submit button with `form={priceFormId}` elsewhere applies the price, then calls `onApplied`. */
export function FilterPanel({
  filters,
  onChange,
  priceFormId,
  onApplied,
}: {
  filters: TourFilters;
  onChange: Change;
  priceFormId?: string;
  onApplied?: () => void;
}) {
  const destinations = useQuery(destinationsQuery);
  const categories = useQuery(categoriesQuery);
  const named = (items: { slug: string; name: string }[] | undefined): Option[] =>
    (items ?? []).map(({ slug, name }) => ({ value: slug, label: name }));

  return (
    <div role="group" aria-label="Filters" className="grid gap-5">
      <FilterSelect
        label="Destination"
        any="Anywhere"
        value={filters.destination}
        options={named(destinations.data)}
        onChange={(destination) => onChange({ destination })}
      />
      <FilterSelect
        label="Month"
        any="Any month"
        value={filters.month}
        options={monthOptions()}
        nameOf={formatMonth}
        onChange={(month) => onChange({ month })}
      />
      <FilterSelect
        label="Type of tour"
        any="Any type"
        value={filters.category}
        options={named(categories.data)}
        onChange={(category) => onChange({ category })}
      />
      <FilterSelect
        label="Length"
        any="Any length"
        value={filters.length}
        options={LENGTHS}
        onChange={(length) => onChange({ length })}
      />
      <PriceFilter
        filters={filters}
        onChange={onChange}
        formId={priceFormId}
        onApplied={onApplied}
      />
      <FilterSelect
        label="Rating"
        any="Any rating"
        value={filters.minRating}
        options={RATINGS}
        onChange={(minRating) => onChange({ minRating })}
      />
    </div>
  );
}
