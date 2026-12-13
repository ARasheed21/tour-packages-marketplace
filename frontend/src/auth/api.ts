import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

import { publishSession } from "./session";

type Schemas = components["schemas"];
export type LoginInput = Schemas["LoginRequest"];
export type TravelerRegisterInput = Schemas["TravelerRegister"];
export type ProviderRegisterInput = Schemas["ProviderRegister"];
export type RegisterInput = TravelerRegisterInput | ProviderRegisterInput;
export type UpdateMeInput = Schemas["UpdateMeRequest"];

export async function login(input: LoginInput) {
  const token = await unwrap(api.POST("/api/v1/auth/login", { body: input }));
  publishSession(token);
  return token.user;
}

/** Creates the account, then signs in with the same details so the person lands signed in. */
export async function register(input: RegisterInput) {
  await unwrap(api.POST("/api/v1/auth/register", { body: input }));
  return login({ email: input.email, password: input.password });
}

export async function logout() {
  try {
    await unwrap(api.POST("/api/v1/auth/logout"));
  } finally {
    // Signed out here even if the API could not be reached; the cookie then simply expires.
    publishSession(null);
  }
}

export function forgotPassword(email: string) {
  return unwrap(api.POST("/api/v1/auth/forgot-password", { body: { email } }));
}

export function resetPassword(token: string, newPassword: string) {
  return unwrap(
    api.POST("/api/v1/auth/reset-password", { body: { token, new_password: newPassword } }),
  );
}

export function getMe() {
  return unwrap(api.GET("/api/v1/me"));
}

export function updateMe(input: UpdateMeInput) {
  return unwrap(api.PATCH("/api/v1/me", { body: input }));
}
