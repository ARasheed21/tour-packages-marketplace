import { api, unwrap } from "@/api/client";
import { ApiError } from "@/api/errors";
import type { components } from "@/api/schema";

import { humanToken } from "./humanCheck";
import { publishSession } from "./session";

type Schemas = components["schemas"];
export type LoginInput = Schemas["LoginRequest"];
export type TravelerRegisterInput = Schemas["TravelerRegister"];
export type ProviderRegisterInput = Schemas["ProviderRegister"];
export type RegisterInput = TravelerRegisterInput | ProviderRegisterInput;
export type UpdateMeInput = Schemas["UpdateMeRequest"];

/** The header that shows the API a person sent the form. None while the check is off. */
async function humanHeader(action: string): Promise<{ "X-Human-Check"?: string }> {
  const token = await humanToken(action);
  return token ? { "X-Human-Check": token } : {};
}

export async function login(input: LoginInput) {
  const send = (header: { "X-Human-Check"?: string } = {}) =>
    unwrap(api.POST("/api/v1/auth/login", { body: input, params: { header } }));
  const token = await send().catch(async (error: unknown) => {
    // After a few wrong passwords from this address, the API wants to know it is a person.
    if (!(error instanceof ApiError) || error.code !== "HUMAN_CHECK_FAILED") throw error;
    const header = await humanHeader("login");
    if (!header["X-Human-Check"]) throw error;
    return send(header);
  });
  publishSession(token);
  return token.user;
}

/** Creates the account, then signs in with the same details so the person lands signed in. */
export async function register(input: RegisterInput) {
  const header = await humanHeader("register");
  await unwrap(api.POST("/api/v1/auth/register", { body: input, params: { header } }));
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

export async function forgotPassword(email: string) {
  const header = await humanHeader("forgot-password");
  return unwrap(api.POST("/api/v1/auth/forgot-password", { body: { email }, params: { header } }));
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

// --- Google sign-in, sign-in methods and sessions (API gateway G2) -----------------------------

export type Identities = Schemas["IdentitiesOut"];
export type SignInSession = Schemas["SessionOut"];

/** A one-time value for the Google button; null while Google sign-in is off on the API. */
export async function googleNonce(): Promise<string | null> {
  const { data, response } = await api.GET("/api/v1/auth/google/nonce");
  if (response.status === 404) return null;
  if (!response.ok || !data) throw new Error(`nonce: ${response.status}`);
  return data.nonce;
}

export async function signInWithGoogle(credential: string) {
  const token = await unwrap(api.POST("/api/v1/auth/google", { body: { credential } }));
  publishSession(token);
  return token.user;
}

export function getIdentities() {
  return unwrap(api.GET("/api/v1/auth/identities"));
}

export function linkGoogle(input: Schemas["GoogleLink"]) {
  return unwrap(api.POST("/api/v1/auth/identities/google", { body: input }));
}

export function unlinkGoogle() {
  return unwrap(api.DELETE("/api/v1/auth/identities/google"));
}

export function getSessions() {
  return unwrap(api.GET("/api/v1/auth/sessions"));
}

export async function endSession(id: string, current: boolean) {
  await unwrap(
    api.DELETE("/api/v1/auth/sessions/{session_id}", { params: { path: { session_id: id } } }),
  );
  if (current) publishSession(null);
}

export function endOtherSessions() {
  return unwrap(api.POST("/api/v1/auth/sessions/end-others"));
}
