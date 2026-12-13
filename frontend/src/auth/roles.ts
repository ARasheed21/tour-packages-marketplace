import type { User } from "./session";

export type Role = User["role"];

/** Where each role lands after signing in, when it did not come from a protected page. */
export function homeFor(role: Role): string {
  switch (role) {
    case "admin":
      return "/admin";
    case "provider":
      return "/provider";
    case "traveler":
      return "/account/bookings";
  }
}

/** Only same-site paths, so a crafted `?next=https://evil.example` link can't send people away. */
export function safeNext(next: string | null | undefined): string | null {
  if (!next?.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return null;
  return next;
}
