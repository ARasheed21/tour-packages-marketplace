import { screen, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import { ADMIN_ID, asAdmin } from "@/test/admin";
import { API, apiError } from "@/test/handlers";
import { renderApp } from "@/test/render";
import { server } from "@/test/server";

import type { Block, BlockInput } from "./api";

function serveBlocks(start: Block[]) {
  let items = start;
  const sent: BlockInput[] = [];
  server.use(
    ...asAdmin,
    http.get(`${API}/admin/blocks`, () => HttpResponse.json({ items })),
    http.post(`${API}/admin/blocks`, async ({ request }) => {
      const body = (await request.json()) as BlockInput;
      sent.push(body);
      const block = makeBlock({ ...body, id: "b2", network: `${body.network}/32` });
      items = [block, ...items];
      return HttpResponse.json(block, { status: 201 });
    }),
    http.delete(`${API}/admin/blocks/:id`, ({ params }) => {
      items = items.filter((block) => block.id !== params.id);
      return new HttpResponse(null, { status: 204 });
    }),
  );
  return sent;
}

function makeBlock(overrides: Partial<Block> = {}): Block {
  return {
    id: "b1",
    network: "198.51.100.0/24",
    reason: "auto",
    created_by: null,
    created_at: "2026-12-21T10:00:00Z",
    expires_at: "2026-12-21T11:00:00Z",
    ...overrides,
  };
}

describe("Blocked addresses", () => {
  it("shows who is blocked and why, and unblocks", async () => {
    serveBlocks([makeBlock()]);
    const { user } = renderApp("/admin/blocks");

    expect(await screen.findByText("198.51.100.0/24")).toBeInTheDocument();
    expect(screen.getByText(/Automatic: too many failed sign-ins/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Unblock 198.51.100.0/24" }));
    expect(await screen.findByText("Nobody is blocked")).toBeInTheDocument();
  });

  it("blocks an address for some hours", async () => {
    const sent = serveBlocks([]);
    const { user } = renderApp("/admin/blocks");

    await user.type(await screen.findByLabelText("Address or network"), "203.0.113.7");
    await user.type(screen.getByLabelText("Reason"), "Scraping");
    await user.type(screen.getByLabelText(/For how many hours/), "2");
    const before = Date.now();
    await user.click(screen.getByRole("button", { name: "Block" }));

    expect(await screen.findByText("203.0.113.7/32")).toBeInTheDocument();
    expect(sent).toMatchObject([{ network: "203.0.113.7", reason: "Scraping" }]);
    const ends = new Date(sent[0]?.expires_at ?? 0).getTime();
    expect(Math.abs(ends - before - 2 * 3_600_000)).toBeLessThan(60_000);
    await waitFor(() => expect(screen.getByLabelText("Reason")).toHaveValue(""));
  });

  it("explains what the API refuses", async () => {
    serveBlocks([makeBlock({ created_by: ADMIN_ID, reason: "x" })]);
    const { user } = renderApp("/admin/blocks");
    await user.type(await screen.findByLabelText("Address or network"), "127.0.0.1");
    await user.type(screen.getByLabelText("Reason"), "me");

    server.use(http.post(`${API}/admin/blocks`, () => apiError(422, "BLOCK_OWN_ADDRESS")));
    await user.click(screen.getByRole("button", { name: "Block" }));
    expect(await screen.findByText("That would block your own address.")).toBeInTheDocument();

    server.use(
      http.post(`${API}/admin/blocks`, () =>
        apiError(422, "VALIDATION_ERROR", [{ field: "network", reason: "not an address" }]),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Block" }));
    expect(await screen.findByText(/Enter an address or a network/)).toBeInTheDocument();
  });
});
