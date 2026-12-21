import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type ApiKey = Schemas["ApiKeyOut"];
export type ApiKeyCreated = Schemas["ApiKeyCreated"];
export type ApiKeyInput = Schemas["ApiKeyCreate"];
export type Scope = ApiKeyInput["scopes"][number];

export const API_KEYS_KEY = ["admin", "api-keys"] as const;

export function listApiKeys() {
  return unwrap(api.GET("/api/v1/admin/api-keys"));
}

export function createApiKey(input: ApiKeyInput) {
  return unwrap(api.POST("/api/v1/admin/api-keys", { body: input }));
}

export function revokeApiKey(id: string) {
  return unwrap(
    api.DELETE("/api/v1/admin/api-keys/{key_id}", { params: { path: { key_id: id } } }),
  );
}
