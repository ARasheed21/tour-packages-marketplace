import { http, HttpResponse } from "msw";

import { ApiError } from "@/api/errors";
import { setAccessToken } from "@/auth/token";
import { API, apiError } from "@/test/handlers";
import { makeMedia, serveMedia } from "@/test/media";
import { server } from "@/test/server";

import { uploadMedia } from "./upload";

const photo = () => new File(["photo-bytes"], "IMG_1.jpg", { type: "image/jpeg" });
const BUCKET = "https://bucket.test/media-private";
/** What the bucket's CORS rule answers (backend/scripts/set_media_cors.py). */
const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "POST, PUT",
  "Access-Control-Allow-Headers": "*",
};

/** The API hands out a presigned form for the bucket, as it does when hosted. */
function direct(fields: Record<string, string> = { key: "raw/m1", policy: "p" }) {
  const created: unknown[] = [];
  server.use(
    http.post(`${API}/media/uploads`, async ({ request }) => {
      created.push({ body: await request.json(), key: request.headers.get("Idempotency-Key") });
      return HttpResponse.json(
        {
          media_id: "m1",
          upload: { mode: "direct", method: "POST", url: BUCKET, fields, expires_at: "2099" },
        },
        { status: 201 },
      );
    }),
    http.post(`${API}/media/m1/complete`, () => HttpResponse.json(makeMedia("m1"))),
    // A progress listener makes the browser ask first.
    http.options(BUCKET, () => new HttpResponse(null, { status: 204, headers: CORS })),
  );
  return created;
}

describe("uploadMedia", () => {
  it("posts the signed form with the file last to the bucket, then completes", async () => {
    const created = direct();
    let form: FormData | null = null;
    server.use(
      http.post(BUCKET, async ({ request }) => {
        form = await request.formData();
        return new HttpResponse(null, { status: 204, headers: CORS });
      }),
    );
    const progress: [number, string][] = [];
    const view = await uploadMedia(photo(), "tour_photo", {
      onProgress: (fraction, stage) => progress.push([fraction, stage]),
    });
    expect(view.status).toBe("ready");
    expect(created).toEqual([
      {
        body: {
          purpose: "tour_photo",
          filename: "IMG_1.jpg",
          content_type: "image/jpeg",
          size_bytes: 11,
        },
        key: expect.stringMatching(/^[0-9a-f-]{36}$/) as string,
      },
    ]);
    const sent = form as FormData | null;
    expect(sent && [...sent.keys()]).toEqual(["key", "policy", "file"]);
    expect(progress.at(0)).toEqual([0, "sending"]);
    expect(progress.at(-1)).toEqual([1, "processing"]);
    expect(progress.map(([fraction]) => fraction)).toEqual(
      [...progress.map(([fraction]) => fraction)].sort((a, b) => a - b),
    );
  });

  it("asks for a fresh link and sends once more when the bucket refuses", async () => {
    const created = direct();
    let tries = 0;
    server.use(
      http.post(BUCKET, () => {
        tries += 1;
        return tries === 1
          ? new HttpResponse("<Error><Code>AccessDenied</Code></Error>", {
              status: 403,
              headers: CORS,
            })
          : new HttpResponse(null, { status: 204, headers: CORS });
      }),
    );
    expect((await uploadMedia(photo(), "tour_photo")).status).toBe("ready");
    expect(tries).toBe(2);
    // The same key, so the API gives the same item again, with a new link.
    const keys = created.map((c) => (c as { key: string }).key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("sends through the API with the access token in proxy mode", async () => {
    setAccessToken("token-1");
    const media = serveMedia();
    let auth: string | null = null;
    server.use(...media.handlers);
    server.use(
      http.put(`${API}/media/:id/content`, ({ request }) => {
        auth = request.headers.get("Authorization");
        return HttpResponse.json(makeMedia("media-1", { status: "uploaded" }), { status: 202 });
      }),
    );
    expect((await uploadMedia(photo(), "tour_photo")).id).toBe("media-1");
    expect(auth).toBe("Bearer token-1");
  });

  it("looks again until the file is processed", async () => {
    const media = serveMedia({ processing: true });
    server.use(...media.handlers);
    const view = await uploadMedia(photo(), "tour_photo");
    expect(view.status).toBe("ready");
    expect(media.state.looks).toBe(1);
  });

  it("explains why processing failed", async () => {
    server.use(...serveMedia({ failing: ["IMG_1.jpg"] }).handlers);
    const error = await uploadMedia(photo(), "tour_photo").catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("MEDIA_PROCESSING_FAILED");
    expect((error as ApiError).message).toBe(
      "This isn't a JPEG, PNG or WebP photo the server can read.",
    );
  });

  it("passes on what the API refuses up front", async () => {
    server.use(http.post(`${API}/media/uploads`, () => apiError(413, "MEDIA_TOO_LARGE")));
    const error = await uploadMedia(photo(), "tour_photo").catch((e: unknown) => e);
    expect((error as ApiError).code).toBe("MEDIA_TOO_LARGE");
  });
});
