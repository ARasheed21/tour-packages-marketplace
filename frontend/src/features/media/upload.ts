import { ApiError, isTemporary, networkError, toApiError } from "@/api/errors";
import { refreshSession } from "@/auth/session";
import { getAccessToken } from "@/auth/token";

import {
  completeUpload,
  createUpload,
  getMedia,
  type MediaView,
  type Purpose,
  type UploadTarget,
} from "./api";
import { fitForUpload } from "./fit";

export type UploadStage = "sending" | "processing";

export interface UploadOptions {
  /** How far it is, from 0 to 1. Sending the file is most of it; processing the rest. */
  onProgress?: (fraction: number, stage: UploadStage) => void;
  signal?: AbortSignal;
}

/** How long to wait between looks while the API processes the file: 0.5 s, 1 s, then 2 s. */
export const POLL_WAITS_MS: readonly number[] = [500, 1000, 2000];
/** After this the photo is still being processed, but the page stops waiting for it. */
export const POLL_LIMIT_MS = 30_000;
/** Sending is this part of the progress bar. Processing is the rest. */
const SENDING_SHARE = 0.9;

/** Not photos, so they are never made smaller. */
const AS_IT_IS: ReadonlySet<Purpose> = new Set(["document", "payout_proof"]);

/** Why processing failed (MediaView.error_code), in words. */
const FAILURES: Record<string, string> = {
  unsupported_content: "This isn't a JPEG, PNG or WebP photo the server can read.",
  too_many_pixels: "This photo has too many pixels. Make it smaller first.",
  too_large: "This file is too large.",
  missing_upload: "The file didn't arrive. Try again.",
  storage_error: "The file couldn't be stored. Try again later.",
  processing_stopped: "This photo couldn't be processed. Try another one.",
};

function abortReason(signal?: AbortSignal): Error {
  const reason: unknown = signal?.reason;
  return reason instanceof Error ? reason : new DOMException("Stopped.", "AbortError");
}

function wait(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(timer);
      reject(abortReason(signal));
    });
  });
}

/** A call that may fail on the way (the connection, or the API waking up) is tried once more. */
async function twice<T>(call: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  try {
    return await call();
  } catch (error) {
    if (!isTemporary(error) || signal?.aborted) throw error;
    await wait(1000, signal);
    return call();
  }
}

/** What the bucket or the API answered, as an ApiError. */
function answerError(xhr: XMLHttpRequest): ApiError {
  let body: unknown = null;
  try {
    body = JSON.parse(xhr.responseText) as unknown;
  } catch {
    // The bucket answers in XML. Its words are not for people.
  }
  const headers = new Headers();
  const retryAfter = xhr.getResponseHeader("Retry-After");
  if (retryAfter) headers.set("Retry-After", retryAfter);
  const error = toApiError(body, new Response(null, { status: xhr.status, headers }));
  if (error.code !== "UNEXPECTED_RESPONSE") return error;
  // The bucket refused the form: its link expired (403), or the file is not what was announced.
  return new ApiError({
    code: "UPLOAD_REFUSED",
    message: "The storage refused the file.",
    status: xhr.status,
  });
}

/** Sends the file as the API said, reporting how many bytes are out. */
function send(
  target: UploadTarget,
  file: File,
  onSent: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(target.method, target.url);
    let body: Document | XMLHttpRequestBodyInit = file;
    if (target.method === "POST") {
      // Straight into the bucket: every field of the signed form, then the file, last.
      const form = new FormData();
      for (const [name, value] of Object.entries(target.fields)) form.append(name, value);
      form.append("file", file);
      body = form;
    } else {
      // Through the API (local development): the access token, and the bytes as they are.
      const token = getAccessToken();
      if (token) xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
    }
    xhr.upload.addEventListener("progress", (event) => {
      if (event.lengthComputable && event.total > 0) onSent(event.loaded / event.total);
    });
    xhr.addEventListener("load", () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else reject(answerError(xhr));
    });
    xhr.addEventListener("error", () => reject(networkError()));
    xhr.addEventListener("abort", () => reject(abortReason(signal)));
    signal?.addEventListener("abort", () => xhr.abort());
    xhr.send(body);
  });
}

/** Sends the file; on a failed connection or an expired link, asks for a new link and tries
 * once more. The proxy upload also refreshes an expired access token once. */
async function sendWithRetry(
  first: UploadTarget,
  file: File,
  fresh: () => Promise<UploadTarget>,
  onSent: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<void> {
  try {
    await send(first, file, onSent, signal);
  } catch (error) {
    if (signal?.aborted || !(error instanceof ApiError)) throw error;
    const expiredToken = first.method === "PUT" && error.status === 401;
    const again = isTemporary(error) || error.code === "UPLOAD_REFUSED" || expiredToken;
    if (!again) throw error;
    if (expiredToken && !(await refreshSession())) throw error;
    onSent(0);
    await send(await fresh(), file, onSent, signal);
  }
}

/** Waits until the API has processed the file, looking less often as time goes by. */
async function processed(first: MediaView, signal?: AbortSignal): Promise<MediaView> {
  let view = first;
  let waited = 0;
  for (let tries = 0; view.status !== "ready" && view.status !== "failed"; tries += 1) {
    if (waited >= POLL_LIMIT_MS) {
      throw new ApiError({
        code: "MEDIA_STILL_PROCESSING",
        message: "The file is still being processed. Try again in a minute.",
        status: 0,
      });
    }
    const ms = POLL_WAITS_MS[Math.min(tries, POLL_WAITS_MS.length - 1)] ?? 2000;
    await wait(ms, signal);
    waited += ms;
    const id = view.id;
    view = await twice(() => getMedia(id, signal), signal);
  }
  return view;
}

/**
 * Uploads a file for a purpose and resolves once it is processed and ready to be used, such as
 * by adding it to a tour. Big photos are made smaller first.
 *
 * Fails with an ApiError: the API's own (MEDIA_TOO_LARGE, MEDIA_TYPE_NOT_ALLOWED, …), or
 * MEDIA_PROCESSING_FAILED with the reason in words, or MEDIA_STILL_PROCESSING after 30 s.
 */
export async function uploadMedia(
  file: File,
  purpose: Purpose,
  { onProgress, signal }: UploadOptions = {},
): Promise<MediaView> {
  const fitting = AS_IT_IS.has(purpose) ? file : await fitForUpload(file);
  const key = crypto.randomUUID();
  const body = {
    purpose,
    filename: file.name || "file",
    content_type: fitting.type || "application/octet-stream",
    size_bytes: fitting.size,
  };
  const start = () => twice(() => createUpload(body, key, signal), signal);
  const created = await start();
  onProgress?.(0, "sending");
  await sendWithRetry(
    created.upload,
    fitting,
    async () => (await start()).upload,
    (sent) => onProgress?.(sent * SENDING_SHARE, "sending"),
    signal,
  );
  onProgress?.(SENDING_SHARE, "processing");
  const completed = await twice(() => completeUpload(created.media_id, signal), signal);
  const view = await processed(completed, signal);
  if (view.status === "failed") {
    throw new ApiError({
      code: "MEDIA_PROCESSING_FAILED",
      message: FAILURES[view.error_code ?? ""] ?? "This file couldn't be processed.",
      status: 422,
    });
  }
  onProgress?.(1, "processing");
  return view;
}
