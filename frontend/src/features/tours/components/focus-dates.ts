/** On the element around the dates of a tour. */
export const DATES_ID = "tour-dates";

/** Moves the keyboard, and with it the page, to the first date that can be chosen. */
export function focusDates(): void {
  document.getElementById(DATES_ID)?.querySelector<HTMLInputElement>("input:enabled")?.focus();
}
