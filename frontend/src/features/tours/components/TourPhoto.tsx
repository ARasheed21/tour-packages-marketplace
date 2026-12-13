import { Mountain } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/cn";

/** A tour photo that fills its box. Without one, or when it fails to load, a navy stand-in. */
export function TourPhoto({
  url,
  alt,
  eager = false,
  fit = "cover",
  className,
}: {
  url: string | undefined;
  /** Empty when the text next to it already says the same. */
  alt: string;
  /** For the photo people see first. Others load when they come near the screen. */
  eager?: boolean;
  fit?: "cover" | "contain";
  className?: string;
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);

  if (!url || failedUrl === url) {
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
    <img
      src={url}
      alt={alt}
      loading={eager ? "eager" : "lazy"}
      fetchPriority={eager ? "high" : "auto"}
      decoding="async"
      onError={() => setFailedUrl(url)}
      className={cn("size-full", fit === "cover" ? "object-cover" : "object-contain", className)}
    />
  );
}
