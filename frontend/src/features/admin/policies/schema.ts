import { z } from "zod";

/** The limits of the API. The last rule is the one that lasts until the start. */
export const MOST_RULES = 5;
const MOST_HOURS = 2160;

const whole = (min: number, max: number) =>
  z
    .string()
    .trim()
    .refine(
      (text) => /^\d+$/.test(text) && Number(text) >= min && Number(text) <= max,
      `Enter a whole number from ${min} to ${max}.`,
    )
    .transform(Number);

export const rulesSchema = z
  .object({
    /** Until this many hours before the start, cancelling costs this much. */
    rules: z.array(z.object({ hours: whole(1, MOST_HOURS), percent: whole(0, 100) })),
    last: whole(0, 100),
  })
  .superRefine(({ rules, last }, context) => {
    const problem = (path: (string | number)[], message: string) =>
      context.addIssue({ code: "custom", path, message });
    rules.forEach(({ hours, percent }, index) => {
      if (rules.findIndex((rule) => rule.hours === hours) < index)
        problem(["rules", index, "hours"], "Another period already ends then.");
      else if (rules.some((rule) => rule.hours > hours && rule.percent > percent))
        problem(
          ["rules", index, "percent"],
          "The penalty can't get smaller as the start gets closer.",
        );
    });
    if (rules.some((rule) => rule.percent > last))
      problem(["last"], "The penalty can't get smaller as the start gets closer.");
  });

export const textSchema = z.object({
  name: z.string().trim().min(1, "Enter a name.").max(80, "Use at most 80 characters."),
  description: z
    .string()
    .trim()
    .min(1, "Say in a sentence or two what travelers have to know.")
    .max(500, "Use at most 500 characters."),
});

/** The rules as the API wants them. */
export function toRules({ rules, last }: z.output<typeof rulesSchema>) {
  return [
    ...rules
      .map(({ hours, percent }) => ({ min_hours_before: hours, penalty_percent: percent }))
      .sort((a, b) => b.min_hours_before - a.min_hours_before),
    { min_hours_before: 0, penalty_percent: last },
  ];
}
