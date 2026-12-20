/** Bigger photos are shrunk before they are sent: quicker on a phone, and the API keeps
 * 2048 px at most anyway. The API itself takes up to 10 MB (MEDIA_TOO_LARGE). */
export const SHRINK_ABOVE_BYTES = 5 * 1024 * 1024;
/** The API keeps photos at this size at most, so nothing is lost by shrinking to it here. */
const MAX_SIDE = 2048;

/** The API refuses bigger PNG and WebP pictures, however few bytes they have. */
const MAX_PIXELS = 16_000_000;

/**
 * Phones take photos of more than 5 MB. This makes such a photo smaller, and one with too many
 * pixels, and returns
 * every other file as it is. A file the browser can't read also stays: the API explains it.
 */
export async function fitForUpload(file: File): Promise<File> {
  try {
    const picture = await createImageBitmap(file);
    if (file.size <= SHRINK_ABOVE_BYTES && picture.width * picture.height <= MAX_PIXELS) {
      picture.close();
      return file;
    }
    const scale = Math.min(1, MAX_SIDE / Math.max(picture.width, picture.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    const context = canvas.getContext("2d");
    if (!context) return file;
    // JPEG has no transparency, which would turn black.
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(picture, 0, 0, canvas.width, canvas.height);
    picture.close();
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, "image/jpeg", 0.9),
    );
    return blob ? new File([blob], file.name, { type: "image/jpeg" }) : file;
  } catch {
    return file;
  }
}
