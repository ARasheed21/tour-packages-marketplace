import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type MediaView = Schemas["MediaView"];
export type UploadCreate = Schemas["UploadCreate"];
export type UploadTarget = Schemas["UploadTarget"];
export type UploadOut = Schemas["UploadOut"];

/** The kinds of upload the API knows (backend/app/media_config.py). */
export type Purpose =
  | "tour_photo"
  | "provider_logo"
  | "avatar"
  | "review_photo"
  | "document"
  | "payout_proof"
  | "payout_proof_image";

/** Starts an upload. The same key within an hour gives the same item, with a fresh link. */
export function createUpload(body: UploadCreate, key: string, signal?: AbortSignal) {
  return unwrap(
    api.POST("/api/v1/media/uploads", {
      body,
      params: { header: { "idempotency-key": key } },
      signal,
    }),
  );
}

/** The file is in the bucket: the API checks it and queues it for processing. */
export function completeUpload(id: string, signal?: AbortSignal) {
  return unwrap(
    api.POST("/api/v1/media/{media_id}/complete", {
      params: { path: { media_id: id } },
      signal,
    }),
  );
}

export function getMedia(id: string, signal?: AbortSignal) {
  return unwrap(
    api.GET("/api/v1/media/{media_id}", { params: { path: { media_id: id } }, signal }),
  );
}
