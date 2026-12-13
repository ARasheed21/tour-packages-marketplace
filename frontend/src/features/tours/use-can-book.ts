import { useAuth } from "@/auth/AuthContext";

/** Visitors log in on the way to the form. The API takes bookings from travelers only. */
export function useCanBook(): boolean {
  const { user } = useAuth();
  return user === null || user.role === "traveler";
}
