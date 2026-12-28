import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { formatMonth, slugLabel } from "@/lib/format";

import { categoriesQuery, destinationsQuery, type TourFeature, tourFeaturesQuery } from "../api";
import { featureGroups, type FeatureKey, featureName, knownFeatures } from "../features";
import {
  isPrice,
  isSentence,
  lengthLabel,
  LENGTHS,
  monthOptions,
  ratingLabel,
  RATINGS,
  type TourFilters,
} from "../search";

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
  const { minPrice, maxPrice } = filters;
  const applied = `${minPrice ?? ""}|${maxPrice ?? ""}`;
  const [shown, setShown] = useState({ minPrice, maxPrice });
  const [min, setMin] = useState(filters.minPrice ?? "");
  const [max, setMax] = useState(filters.maxPrice ?? "");
  const [error, setError] = useState<string | null>(null);
  const errorId = useId();

  // The range changed elsewhere: a removed chip, the back button, a sentence that is understood
  // now. The other end stays as it is: somebody may be typing there.
  if (shown.minPrice !== minPrice || shown.maxPrice !== maxPrice) {
    setShown({ minPrice, maxPrice });
    if (shown.minPrice !== minPrice) setMin(minPrice ?? "");
    if (shown.maxPrice !== maxPrice) setMax(maxPrice ?? "");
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

/** One checkbox per feature. A chosen one is there even when the list of features isn't. */
function FeatureFilter({
  chosen,
  wished,
  onChange,
}: {
  chosen: readonly FeatureKey[];
  /** Beside a sentence, tours whose provider hasn't answered are found too. */
  wished: boolean;
  onChange: (features: FeatureKey[]) => void;
}) {
  const { data: list = [] } = useQuery(tourFeaturesQuery);
  // The address follows a moment later. Until then a box stays as it was clicked, and the next
  // click adds to it.
  const [shown, setShown] = useState(chosen);
  const [ticked, setTicked] = useState(chosen);
  if (shown.join() !== chosen.join()) {
    setShown(chosen);
    setTicked(chosen);
  }
  const missing = ticked.filter((key) => !list.some((feature) => feature.key === key));
  if (!list.length && !missing.length) return null;

  const checkbox = ({ key, label }: Pick<TourFeature, "key" | "label">) => (
    <label
      key={key}
      className="flex min-h-9 cursor-pointer items-center gap-2.5 text-sm max-lg:min-h-11"
    >
      <input
        type="checkbox"
        className="size-4.5 shrink-0 cursor-pointer accent-primary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
        checked={ticked.some((other) => other === key)}
        onChange={(event) => {
          const next = event.target.checked
            ? knownFeatures([...ticked, key])
            : ticked.filter((other) => other !== key);
          setTicked(next);
          onChange(next);
        }}
      />
      {label}
    </label>
  );
  return (
    <fieldset>
      <legend className="text-sm font-medium">Features</legend>
      <p className="mt-0.5 text-xs text-muted-foreground">
        {wished ? "Tours that confirm them come first" : "Confirmed by the provider"}
      </p>
      {missing.map((key) => checkbox({ key, label: featureName(list, key) }))}
      {featureGroups(list).map(({ title, features }) => (
        <fieldset key={title} className="mt-3">
          <legend className="text-xs font-semibold text-muted-foreground">{title}</legend>
          {features.map(checkbox)}
        </fieldset>
      ))}
    </fieldset>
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
        nameOf={lengthLabel}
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
        nameOf={ratingLabel}
        onChange={(minRating) => onChange({ minRating })}
      />
      <FeatureFilter
        wished={isSentence(filters)}
        chosen={filters.features}
        onChange={(features) => onChange({ features })}
      />
    </div>
  );
}
