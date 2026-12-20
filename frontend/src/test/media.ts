import { http, HttpResponse } from "msw";

import type { MediaView } from "@/features/media/api";

import { API } from "./handlers";

/** What the media API answers for one item. */
export function makeMedia(id: string, overrides: Partial<MediaView> = {}): MediaView {
  return {
    id,
    purpose: "tour_photo",
    status: "ready",
    content_type: "image/webp",
    size_bytes: 1000,
    width: 1600,
    height: 1200,
    urls: {
      thumb: `https://photos.test/${id}/thumb.webp`,
      medium: `https://photos.test/${id}/medium.webp`,
      large: `https://photos.test/${id}/large.webp`,
    },
    error_code: null,
    attached: false,
    ...overrides,
  };
}

/**
 * The media API in proxy mode, as on a PC: create, send through the API, complete. Files whose
 * names are in `failing` fail processing; `processing` makes complete answer "processing", so
 * the page has to look again.
 */
export function serveMedia({
  failing = [],
  processing = false,
}: { failing?: string[]; processing?: boolean } = {}) {
  const state = { names: new Map<string, string>(), sent: [] as string[], looks: 0 };
  const view = (id: string, status: MediaView["status"]) => {
    const failed = failing.includes(state.names.get(id) ?? "");
    return failed
      ? makeMedia(id, { status: "failed", urls: {}, error_code: "unsupported_content" })
      : makeMedia(id, status === "ready" ? {} : { status, urls: {} });
  };
  const handlers = [
    http.post(`${API}/media/uploads`, async ({ request }) => {
      const body = (await request.json()) as { filename: string };
      const id = `media-${state.names.size + 1}`;
      state.names.set(id, body.filename);
      return HttpResponse.json(
        {
          media_id: id,
          upload: {
            mode: "proxy",
            method: "PUT",
            url: `/api/v1/media/${id}/content`,
            fields: {},
            expires_at: "2099-01-01T00:00:00Z",
          },
        },
        { status: 201 },
      );
    }),
    http.put(`${API}/media/:id/content`, ({ params }) => {
      state.sent.push(String(params.id));
      return HttpResponse.json(view(String(params.id), "uploaded"), { status: 202 });
    }),
    http.post(`${API}/media/:id/complete`, ({ params }) =>
      HttpResponse.json(view(String(params.id), processing ? "processing" : "ready"), {
        status: 202,
      }),
    ),
    http.get(`${API}/media/:id`, ({ params }) => {
      state.looks += 1;
      return HttpResponse.json(view(String(params.id), "ready"));
    }),
  ];
  return { state, handlers };
}
