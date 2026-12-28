import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import type { SyntheticEvent } from "react";
import { useNavigate } from "react-router";

import { Button } from "@/components/ui/button";
import { FormField } from "@/components/ui/form-field";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { categoriesQuery } from "@/features/tours/api";
import { toursPath } from "@/features/tours/paths";
import {
  MAX_SENTENCE_LENGTH,
  SENTENCE_EXAMPLE,
  monthOptions,
  readFilters,
} from "@/features/tours/search";

/** The white search box on the picture at the top. */
export function HeroSearch() {
  const navigate = useNavigate();
  const categories = useQuery(categoriesQuery);

  const onSubmit = (event: SyntheticEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const params = new URLSearchParams();
    for (const [key, value] of form) if (typeof value === "string") params.set(key, value);
    void navigate(toursPath(readFilters(params)));
  };

  return (
    <form
      role="search"
      onSubmit={onSubmit}
      className="grid gap-3.5 rounded-[20px] bg-surface p-4.5 text-left shadow-panel sm:grid-cols-2 sm:items-end lg:grid-cols-[1fr_12rem_12rem_auto]"
    >
      <FormField label="What are you looking for?">
        <Input
          name="ask"
          type="search"
          dir="auto"
          placeholder={SENTENCE_EXAMPLE}
          maxLength={MAX_SENTENCE_LENGTH}
        />
      </FormField>
      <FormField label="Month">
        <Select name="month">
          <option value="">Any month</option>
          {monthOptions().map(({ value, label }) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </FormField>
      <FormField label="Type of tour">
        <Select name="category">
          <option value="">Any type</option>
          {categories.data?.map((category) => (
            <option key={category.id} value={category.slug}>
              {category.name}
            </option>
          ))}
        </Select>
      </FormField>
      <Button type="submit" size="lg" className="font-bold">
        <Search aria-hidden />
        Search
      </Button>
    </form>
  );
}
