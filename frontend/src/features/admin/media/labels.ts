import type { MediaStatus, RemovalReason } from "../api";

/** Why an admin removed an upload, as the audit log shows it. */
export const REMOVAL_REASONS: Record<RemovalReason, string> = {
  inappropriate: "Reason: not appropriate for the site.",
  copyright: "Reason: belongs to somebody else (copyright).",
  personal_data: "Reason: shows personal details.",
  poor_quality: "Reason: poor quality.",
  owner_request: "Reason: the owner asked for it.",
  other: "Reason: other.",
};

/** The same reasons, for the choice in the window. */
export const REASON_CHOICES: readonly (readonly [RemovalReason, string])[] = [
  ["inappropriate", "Not appropriate for the site"],
  ["copyright", "Belongs to somebody else (copyright)"],
  ["personal_data", "Shows personal details"],
  ["poor_quality", "Poor quality"],
  ["owner_request", "The owner asked for it"],
  ["other", "Other"],
];

export const STATUS_LABEL: Record<MediaStatus, string> = {
  pending: "Waiting for the file",
  uploaded: "Queued",
  processing: "Processing",
  ready: "Ready",
  failed: "Failed",
  deleted: "Being removed",
};

export const PURPOSE_LABEL: Record<string, string> = {
  tour_photo: "Tour photos",
  provider_logo: "Provider logos",
  avatar: "Profile pictures",
  review_photo: "Review photos",
  document: "Documents",
  payout_proof: "Bank confirmations (PDF)",
  payout_proof_image: "Bank confirmations (pictures)",
};

/** Why processing failed (error_code), in words. */
export const FAILURE_LABEL: Record<string, string> = {
  unsupported_content: "Not an image the server can read",
  too_many_pixels: "Too many pixels",
  too_large: "Too large",
  missing_upload: "The file never arrived",
  storage_error: "Could not be stored",
  processing_stopped: "Processing stopped every time",
  unknown_purpose: "Unknown kind of upload",
  backfill_failed: "Old photo: smaller sizes could not be made",
};

/** 1536 bytes is "1.5 KB". */
export function formatBytes(bytes: number): string {
  const units = ["bytes", "KB", "MB", "GB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1;
  return `${value.toLocaleString("en-US", { maximumFractionDigits: digits })} ${units[unit]}`;
}
