/** Round numbers for the axis, from 0 to at least `max`: 0, 5, 10. Counts have no halves. */
export function axisTicks(max: number): number[] {
  if (max <= 1) return [0, 1];
  const rough = max / 3;
  const power = 10 ** Math.floor(Math.log10(rough));
  const nice = [1, 2, 5, 10].find((n) => n * power >= rough) ?? 10;
  const step = Math.max(1, nice * power);
  return Array.from({ length: Math.ceil(max / step) + 1 }, (_, i) => i * step);
}
