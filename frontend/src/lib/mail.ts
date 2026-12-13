/** A link that writes to this address. Encoded, so nothing typed into it can add a subject or a copy. */
export function mailto(email: string): string {
  return `mailto:${encodeURIComponent(email).replaceAll("%40", "@")}`;
}
