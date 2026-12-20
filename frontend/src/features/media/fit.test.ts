import { fitForUpload } from "./photo-size";

/** jsdom can't read pictures, so these stand in for the browser. */
function pretendPicture(width: number, height: number) {
  const drawn: number[][] = [];
  vi.stubGlobal("createImageBitmap", () => Promise.resolve({ width, height, close: () => {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    fillRect: () => {},
    drawImage: (_: unknown, ...box: number[]) => drawn.push(box),
  } as unknown as null);
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done, type) =>
    done(new Blob(["small"], { type: type ?? "" })),
  );
  return drawn;
}

function photo(bytes: number): File {
  return new File([new Uint8Array(bytes)], "photo.png", { type: "image/png" });
}

describe("fitForUpload", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("leaves a photo alone that the API takes", async () => {
    pretendPicture(3000, 2000);
    const file = photo(10);
    expect(await fitForUpload(file)).toBe(file);
  });

  it.each([
    ["too many bytes", 6 * 1024 * 1024, 4096, 3072],
    ["too many pixels", 10, 8000, 6000],
  ])("shrinks a photo with %s", async (_, bytes, width, height) => {
    const drawn = pretendPicture(width, height);
    const result = await fitForUpload(photo(bytes));
    expect(result.type).toBe("image/jpeg");
    expect(result.size).toBeLessThan(10);
    expect(drawn).toEqual([[0, 0, 2048, 1536]]);
  });

  it("leaves a file alone that is no picture", async () => {
    vi.stubGlobal("createImageBitmap", () => Promise.reject(new Error("no picture")));
    const file = photo(10);
    expect(await fitForUpload(file)).toBe(file);
  });
});
