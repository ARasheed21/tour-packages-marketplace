/** What is wrong with an IBAN, or null. The API checks the same (ISO 13616). */
export function ibanProblem(value: string): string | null {
  const iban = value.replace(/\s/g, "").toUpperCase();
  if (!iban) return "Enter the IBAN of your account.";
  if (!/^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/.test(iban)) {
    return "An IBAN starts with two letters and two digits, such as EG38.";
  }
  if (iban.startsWith("EG") && iban.length !== 29) {
    return `An Egyptian IBAN has 29 characters. This one has ${iban.length}.`;
  }
  let rest = 0;
  for (const char of iban.slice(4) + iban.slice(0, 4)) {
    const part = parseInt(char, 36);
    rest = (rest * (part > 9 ? 100 : 10) + part) % 97;
  }
  return rest === 1 ? null : "This IBAN isn't right. Compare it with your bank's papers.";
}
