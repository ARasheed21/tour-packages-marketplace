import { z } from "zod";

// The limits match the API contract (docs/openapi.json), so most mistakes are caught while typing.
export const email = z.email("Enter a valid email address.").max(254);
export const newPassword = z
  .string()
  .min(8, "Use at least 8 characters.")
  .max(128, "Use at most 128 characters.");
export const name = z.string().trim().min(1, "Enter your name.").max(120);
export const optionalText = (max: number) =>
  z
    .string()
    .trim()
    .max(max, `Use at most ${max} characters.`)
    .transform((value) => value || null);
export const phone = z
  .string()
  .trim()
  .refine(
    (v) => v === "" || (v.length >= 3 && v.length <= 32),
    "Enter a phone number of 3 to 32 characters.",
  )
  .transform((value) => value || null);

export const loginSchema = z.object({
  email,
  password: z.string().min(1, "Enter your password.").max(128),
});

/** One flat form for both account types; the business fields only count for providers. */
export const registerSchema = z
  .object({
    account_type: z.enum(["traveler", "provider"]),
    name,
    email,
    phone,
    password: newPassword,
    business_name: z.string().trim().max(160, "Use at most 160 characters."),
    location: optionalText(160),
    description: optionalText(5000),
  })
  .refine((v) => v.account_type === "traveler" || v.business_name.length > 0, {
    path: ["business_name"],
    error: "Enter your business name.",
  });

export const forgotSchema = z.object({ email });

export const resetSchema = z
  .object({
    token: z.string().trim().min(1, "Enter the code from the email.").max(256),
    new_password: newPassword,
    confirm: z.string(),
  })
  .refine((v) => v.new_password === v.confirm, {
    path: ["confirm"],
    error: "The passwords don't match.",
  });

export const profileSchema = z.object({ name, phone });
