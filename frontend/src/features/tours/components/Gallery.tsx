import * as Dialog from "@radix-ui/react-dialog";
import { ChevronLeft, ChevronRight, Images, X } from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/cn";

import type { TourImage } from "../api";
import { PHOTO_SIZES } from "./photo-sizes";
import { TourPhoto } from "./TourPhoto";

const round =
  "grid size-11 place-items-center rounded-full bg-white/15 text-white hover:bg-white/30 focus-visible:outline-2 focus-visible:outline-white";

/** The first photo large, up to four more beside it, and all of them full screen. */
export function Gallery({ images, title }: { images: TourImage[]; title: string }) {
  const [open, setOpen] = useState<number | null>(null);
  const altOf = (index: number) =>
    images[index]?.alt_text ?? `${title}, photo ${index + 1} of ${images.length}`;

  if (images.length === 0) {
    return (
      <div className="h-52 overflow-hidden rounded-panel sm:h-72">
        <TourPhoto photo={undefined} sizes={PHOTO_SIZES.cover} alt="" />
      </div>
    );
  }

  const side = images.slice(1, 5);
  const move = (by: number) =>
    setOpen((index) => (index === null ? null : (index + by + images.length) % images.length));

  return (
    <div className="relative">
      <div
        className={cn(
          "grid h-64 gap-2 overflow-hidden rounded-panel sm:h-96 lg:h-[28rem]",
          side.length === 1 && "md:grid-cols-2",
          side.length === 2 && "md:grid-cols-[2fr_1fr] md:grid-rows-2",
          side.length === 3 && "md:grid-cols-[2fr_1fr] md:grid-rows-3",
          side.length === 4 && "md:grid-cols-[2fr_1fr_1fr] md:grid-rows-2",
        )}
      >
        {images.slice(0, 5).map((image, index) => (
          <button
            key={image.id}
            type="button"
            onClick={() => setOpen(index)}
            aria-label={`Open photo ${index + 1} of ${images.length}`}
            className={cn(
              "min-h-0 min-w-0 overflow-hidden focus-visible:outline-3 focus-visible:-outline-offset-4 focus-visible:outline-accent",
              // Phones show the first photo only. The rest are one tap away.
              index === 0 ? "md:row-span-full" : "hidden md:block",
            )}
          >
            <TourPhoto
              photo={image}
              sizes={index === 0 ? PHOTO_SIZES.cover : PHOTO_SIZES.side}
              alt=""
              eager={index === 0}
            />
          </button>
        ))}
      </div>
      {images.length > 1 ? (
        <span
          aria-hidden
          className="pointer-events-none absolute right-3 bottom-3 inline-flex items-center gap-1.5 rounded-full bg-[rgb(0_20_40/0.75)] px-3 py-1.5 text-sm font-medium text-white"
        >
          <Images className="size-4" />
          {images.length} photos
        </span>
      ) : null}

      <Dialog.Root
        open={open !== null}
        onOpenChange={(next) => {
          if (!next) setOpen(null);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-[rgb(0_15_30/0.94)]" />
          <Dialog.Content
            aria-describedby={undefined}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight") move(1);
              if (event.key === "ArrowLeft") move(-1);
            }}
            className="fixed inset-0 z-50 flex flex-col p-3 text-white focus:outline-none sm:p-6"
          >
            <div className="flex items-center justify-between gap-4 pb-3">
              <Dialog.Title className="sr-only">Photos of {title}</Dialog.Title>
              <p aria-live="polite" className="text-sm">
                {(open ?? 0) + 1} of {images.length}
              </p>
              <Dialog.Close className={round} aria-label="Close photos">
                <X className="size-5" aria-hidden />
              </Dialog.Close>
            </div>
            <div className="min-h-0 flex-1">
              {open === null ? null : (
                <TourPhoto
                  key={open}
                  photo={images[open]}
                  sizes={PHOTO_SIZES.full}
                  alt={altOf(open)}
                  eager
                  fit="contain"
                />
              )}
            </div>
            {images.length > 1 ? (
              <div className="flex justify-center gap-4 pt-3">
                <button
                  type="button"
                  className={round}
                  onClick={() => move(-1)}
                  aria-label="Previous photo"
                >
                  <ChevronLeft className="size-5" aria-hidden />
                </button>
                <button
                  type="button"
                  className={round}
                  onClick={() => move(1)}
                  aria-label="Next photo"
                >
                  <ChevronRight className="size-5" aria-hidden />
                </button>
              </div>
            ) : null}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
