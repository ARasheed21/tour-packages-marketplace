/** On the element around the month and the dates of a tour. */
export const DATES_ID = "tour-dates";

/**
 * Moves the keyboard, and with it the page, to the first date that can be chosen. In a month
 * without one, to the choice of the month.
 */
export function focusDates(): void {
  const dates = document.getElementById(DATES_ID);
  const first =
    dates?.querySelector<HTMLElement>("input:enabled") ??
    dates?.querySelector<HTMLElement>("select");
  first?.focus();
}
