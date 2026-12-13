const UUID = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

/** The API answers 422 to an id that can't be one. Pages treat it as "not found" instead. */
export function isUuid(value: string): boolean {
  return UUID.test(value);
}
