/** Addresses as numbers, for the block list and the rate limits. */

export interface Address {
  bits: 32 | 128;
  value: bigint;
}

function parseV4(text: string): bigint | null {
  const parts = text.split(".");
  if (parts.length !== 4) return null;
  let value = 0n;
  for (const part of parts) {
    if (!/^\d{1,3}$/.test(part) || Number(part) > 255) return null;
    value = (value << 8n) | BigInt(part);
  }
  return value;
}

function parseV6(text: string): bigint | null {
  let source = text;
  const lastColon = source.lastIndexOf(":");
  const tail = source.slice(lastColon + 1);
  if (tail.includes(".")) {
    // ::ffff:203.0.113.7
    const v4 = parseV4(tail);
    if (v4 === null) return null;
    source = `${source.slice(0, lastColon + 1)}${(v4 >> 16n).toString(16)}:${(v4 & 0xffffn).toString(16)}`;
  }
  const halves = source.split("::");
  if (halves.length > 2) return null;
  const groups = (half: string | undefined) => (half ? half.split(":") : []);
  const head = groups(halves[0]);
  const rest = groups(halves[1]);
  const missing = 8 - head.length - rest.length;
  if (halves.length === 2 ? missing < 1 : missing !== 0) return null;
  let value = 0n;
  for (const group of [...head, ...Array<string>(missing).fill("0"), ...rest]) {
    if (!/^[0-9a-f]{1,4}$/i.test(group)) return null;
    value = (value << 16n) | BigInt(`0x${group}`);
  }
  return value;
}

/** An IPv4 address inside IPv6 (::ffff:a.b.c.d) counts as the IPv4 address. */
export function parseAddress(text: string): Address | null {
  if (!text.includes(":")) {
    const value = parseV4(text);
    return value === null ? null : { bits: 32, value };
  }
  const value = parseV6(text);
  if (value === null) return null;
  return value >> 32n === 0xffffn ? { bits: 32, value: value & 0xffffffffn } : { bits: 128, value };
}

export interface Network extends Address {
  prefix: number;
}

export function parseNetwork(text: string): Network | null {
  const [address = "", length, ...more] = text.split("/");
  const parsed = parseAddress(address);
  if (!parsed || more.length || (length !== undefined && !/^\d{1,3}$/.test(length))) return null;
  const prefix = length === undefined ? parsed.bits : Number(length);
  return prefix <= parsed.bits ? { ...parsed, prefix } : null;
}

export function contains(network: Network, address: Address): boolean {
  if (network.bits !== address.bits) return false;
  const rest = BigInt(network.bits - network.prefix);
  return network.value >> rest === address.value >> rest;
}

/** Whom an address limit counts: the address, or its /64 for IPv6, which one home gets whole. */
export function limitKey(text: string): string {
  const address = parseAddress(text);
  return address?.bits === 128 ? `${(address.value >> 64n).toString(16)}::/64` : text;
}
