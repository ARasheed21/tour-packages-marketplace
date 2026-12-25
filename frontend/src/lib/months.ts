/** A calendar month as the API writes it, such as "2027-03". */
const MONTH = /^20\d{2}-(?:0[1-9]|1[0-2])$/;

export function readMonth(value: string | null): string | null {
  return value && MONTH.test(value) ? value : null;
}

/** The month of a day such as "2027-03-14". */
export function monthOf(day: string): string {
  return day.slice(0, 7);
}

/** This month on the visitor's calendar and the ones after it, `count` in all. */
export function comingMonths(count: number, now = new Date()): string[] {
  return Array.from({ length: count }, (_, i) => {
    const month = now.getMonth() + i;
    const year = now.getFullYear() + Math.floor(month / 12);
    return `${year}-${String((month % 12) + 1).padStart(2, "0")}`;
  });
}

export function isOver(month: string, now = new Date()): boolean {
  const [current = ""] = comingMonths(1, now);
  return month < current;
}
