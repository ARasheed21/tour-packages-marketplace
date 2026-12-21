import { api, unwrap } from "@/api/client";
import type { components } from "@/api/schema";

type Schemas = components["schemas"];
export type Block = Schemas["BlockOut"];
export type BlockInput = Schemas["BlockCreate"];

export const BLOCKS_KEY = ["admin", "blocks"] as const;

export function listBlocks() {
  return unwrap(api.GET("/api/v1/admin/blocks"));
}

export function createBlock(input: BlockInput) {
  return unwrap(api.POST("/api/v1/admin/blocks", { body: input }));
}

export function removeBlock(id: string) {
  return unwrap(
    api.DELETE("/api/v1/admin/blocks/{block_id}", { params: { path: { block_id: id } } }),
  );
}
