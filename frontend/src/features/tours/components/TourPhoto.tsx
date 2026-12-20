import { Mountain } from "lucide-react";
import { useState } from "react";

import { MediaImage } from "@/features/media/MediaImage";
import { cn } from "@/lib/cn";

/** What the API gives for a photo: its sizes by name, and the large one. */
export interface PhotoUrls {
  url: string;
  urls: Readonly<Record<string, string>>;
}

/** A tour photo that fills its box, in the size that fits it. Without one, or when it fails to
 * load, a navy stand-in. */
export function TourPhoto({
  photo,
  sizes,
  alt,
  eager = false,
  fit = "cover",
  className,
}: {
  photo: PhotoUrls | undefined | null;
  /** How wide the photo is shown, such as "(min-width: 768px) 33vw, 100vw". */
  sizes: string;
  /** Empty when the text next to it already says the same. */
  alt: string;
  /** For the photo people see first. Others load when they come near the screen. */
  eager?: boolean;
  fit?: "cover" | "contain";
  className?: string;
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const urls = photo ? (Object.keys(photo.urls).length ? photo.urls : { large: photo.url }) : null;

  if (!photo || !urls || failedUrl === photo.url) {
    return (
      <div
        {...(alt ? { role: "img", "aria-label": alt } : { "aria-hidden": true })}
        className={cn(
          "grid size-full place-items-center bg-linear-160 from-primary-light to-footer text-accent/70",
          className,
        )}
      >
        <Mountain className="size-10" strokeWidth={1.5} aria-hidden />
      </div>
    );
  }
  return (
    <MediaImage
      urls={urls}
      sizes={sizes}
      alt={alt}
      eager={eager}
      onError={() => setFailedUrl(photo.url)}
      className={cn("size-full", fit === "cover" ? "object-cover" : "object-contain", className)}
    />
  );
}
