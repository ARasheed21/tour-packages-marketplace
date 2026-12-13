import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, ImagePlus, Star } from "lucide-react";
import { type ChangeEvent, useRef, useState } from "react";

import { ApiError, errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { stopLoading } from "@/lib/query";

import {
  deletePhoto,
  forgetTourLists,
  orderPhotos,
  type OwnTour,
  ownTourQuery,
  uploadPhoto,
} from "../api";
import { fitForUpload, MAX_PHOTO_BYTES } from "./photo-size";

/** The button that adds photos, for links that lead there. */
export const PHOTOS_ID = "add-photos";

type Photo = OwnTour["images"][number];
interface Failure {
  file: File;
  reason: string;
}

/** Whether this says something about the photo, so the next one can still work. */
function isAboutThePhoto(error: unknown): boolean {
  return error instanceof ApiError && [413, 415, 422].includes(error.status);
}

async function send(tourId: string, file: File): Promise<Photo> {
  const fitting = await fitForUpload(file);
  if (fitting.size > MAX_PHOTO_BYTES) {
    throw new ApiError({ code: "PAYLOAD_TOO_LARGE", message: "", status: 413 });
  }
  return uploadPhoto(tourId, fitting);
}

/** The photos of a tour. Each change is saved at once, apart from the form. */
export function TourPhotos({
  tour,
  editable,
  onSending,
}: {
  tour: OwnTour;
  editable: boolean;
  /** Told when photos start and stop being sent. */
  onSending?: (sending: boolean) => void;
}) {
  const queryClient = useQueryClient();
  const { queryKey } = ownTourQuery(tour.id);
  const [progress, setProgress] = useState<string | null>(null);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [problem, setProblem] = useState<string | null>(null);
  const [news, setNews] = useState("");
  const ordering = useRef(false);
  const picker = useRef<HTMLInputElement>(null);
  const add = useRef<HTMLButtonElement>(null);
  const photos = tour.images;

  const show = (change: (images: Photo[]) => Photo[]) => {
    stopLoading(queryClient, queryKey);
    queryClient.setQueryData(queryKey, (old) => old && { ...old, images: change(old.images) });
  };
  const reload = () => {
    void queryClient.invalidateQueries({ queryKey });
    forgetTourLists(queryClient);
  };

  const upload = async (files: File[]) => {
    const failed: Failure[] = [];
    setFailures([]);
    setProblem(null);
    setNews("");
    onSending?.(true);
    for (const [index, file] of files.entries()) {
      setProgress(
        files.length === 1
          ? "Sending the photo…"
          : `Sending photo ${index + 1} of ${files.length}…`,
      );
      try {
        const photo = await send(tour.id, file);
        show((images) => [...images, photo]);
      } catch (error) {
        failed.push({ file, reason: errorMessage(error) });
        if (!isAboutThePhoto(error)) {
          // The connection, the limit or the tour itself: the others would fail the same way.
          for (const other of files.slice(index + 1))
            failed.push({ file: other, reason: "Not sent." });
          break;
        }
      }
    }
    setProgress(null);
    onSending?.(false);
    setFailures(failed);
    const sent = files.length - failed.length;
    if (sent > 0) setNews(sent === 1 ? "1 photo added." : `${sent} photos added.`);
    reload();
  };

  const onPick = (event: ChangeEvent<HTMLInputElement>) => {
    const files = [...(event.target.files ?? [])];
    // So the same file can be chosen again after a failure.
    event.target.value = "";
    if (files.length) void upload(files);
  };

  const move = async (photo: Photo, to: number, button: HTMLElement) => {
    if (ordering.current) return;
    ordering.current = true;
    setProblem(null);
    const order = photos.filter(({ id }) => id !== photo.id);
    order.splice(to, 0, photo);
    show(() => order);
    setNews(to === 0 ? "This photo is the cover now." : `Photo moved to place ${to + 1}.`);
    // Moving the photo on the page can drop the focus from its button.
    setTimeout(() => button.focus());
    try {
      const saved = await orderPhotos(
        tour.id,
        order.map(({ id }) => id),
      );
      show(() => saved);
      forgetTourLists(queryClient);
    } catch (error) {
      setNews("");
      setProblem(`The order was not saved. ${errorMessage(error)}`);
      reload();
    } finally {
      ordering.current = false;
    }
  };

  return (
    <section aria-labelledby="photos-title">
      <Card className="p-5 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h2 id="photos-title" className="text-lg font-semibold">
              Photos
            </h2>
            {editable ? (
              <p className="mt-0.5 text-sm text-muted-foreground">
                JPEG, PNG or WebP. The first photo is the cover. Photos are saved at once.
              </p>
            ) : null}
          </div>
          {editable ? (
            <>
              <input
                ref={picker}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                multiple
                hidden
                aria-label="Photo files"
                onChange={onPick}
              />
              <Button
                id={PHOTOS_ID}
                ref={add}
                type="button"
                variant="outline"
                loading={progress !== null}
                onClick={() => picker.current?.click()}
              >
                <ImagePlus aria-hidden />
                Add photos
              </Button>
            </>
          ) : null}
        </div>

        <p role="status" className="mt-3 text-sm font-medium empty:hidden">
          {progress ?? news}
        </p>
        {problem ? (
          <Alert tone="danger" className="mt-4">
            {problem}
          </Alert>
        ) : null}
        {failures.length ? (
          <Alert tone="danger" className="mt-4">
            <p className="font-semibold">
              {failures.length === 1
                ? "1 photo was not added"
                : `${failures.length} photos were not added`}
            </p>
            <ul className="grid gap-0.5">
              {failures.map(({ file, reason }, index) => (
                <li key={index} className="wrap-anywhere">
                  {file.name}: {reason}
                </li>
              ))}
            </ul>
            <div className="mt-2">
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => void upload(failures.map(({ file }) => file))}
              >
                Try again
              </Button>
            </div>
          </Alert>
        ) : null}

        {photos.length ? (
          <ul className="mt-5 grid grid-cols-2 gap-4 sm:grid-cols-3">
            {photos.map((photo, index) => (
              <li key={photo.id} className="min-w-0">
                <div className="relative aspect-3/2 overflow-hidden rounded-button">
                  <TourPhoto
                    url={photo.url}
                    alt={photo.alt_text ?? `Photo ${index + 1} of ${photos.length}`}
                  />
                  {index === 0 ? (
                    <span className="absolute top-2 left-2 rounded-full bg-primary px-2.5 py-1 text-xs font-semibold text-accent">
                      Cover
                    </span>
                  ) : null}
                </div>
                {editable ? (
                  <PhotoTools
                    index={index}
                    count={photos.length}
                    movable={progress === null}
                    onMove={(to, button) => void move(photo, to, button)}
                    onRemove={async () => {
                      await deletePhoto(tour.id, photo.id);
                      show((images) => images.filter(({ id }) => id !== photo.id));
                      setNews("Photo removed.");
                      forgetTourLists(queryClient);
                    }}
                    onRefused={reload}
                    onClosed={() => add.current?.focus()}
                  />
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-5 rounded-button border border-dashed border-input p-6 text-center text-sm text-muted-foreground">
            No photos yet. Wide photos taken by daylight work best.
          </p>
        )}
      </Card>
    </section>
  );
}

function PhotoTools({
  index,
  count,
  movable,
  onMove,
  onRemove,
  onRefused,
  onClosed,
}: {
  index: number;
  count: number;
  /** The API wants every photo in the order, so not while one is on its way. */
  movable: boolean;
  onMove: (to: number, button: HTMLElement) => void;
  onRemove: () => Promise<void>;
  onRefused: () => void;
  onClosed: () => void;
}) {
  const name = `photo ${index + 1}`;
  const moves = [
    { label: `Make ${name} the cover`, to: 0, Icon: Star, off: index === 0 },
    { label: `Move ${name} earlier`, to: index - 1, Icon: ArrowLeft, off: index === 0 },
    { label: `Move ${name} later`, to: index + 1, Icon: ArrowRight, off: index === count - 1 },
  ];
  return (
    <div className="mt-1.5 flex flex-wrap items-center">
      {moves.map(({ label, to, Icon, off }, position) => (
        // Not `disabled`, so the keyboard focus stays when a photo reaches the end.
        <Button
          key={position}
          type="button"
          variant="ghost"
          size="icon"
          aria-label={label}
          title={label}
          aria-disabled={off || !movable || undefined}
          className="aria-disabled:cursor-default aria-disabled:opacity-35 aria-disabled:hover:bg-transparent"
          onClick={(event) => {
            if (!off && movable) onMove(to, event.currentTarget);
          }}
        >
          <Icon aria-hidden />
        </Button>
      ))}
      <ActionDialog
        label="Remove"
        confirmLabel="Remove photo"
        danger
        button={{
          variant: "ghost",
          size: "sm",
          className: "ml-auto px-2 text-danger",
          "aria-label": `Remove ${name}`,
        }}
        title="Remove this photo?"
        description="It is deleted for good. You can add it again from your device."
        keepLabel="Keep photo"
        run={onRemove}
        onRefused={onRefused}
        onClosed={onClosed}
      />
    </div>
  );
}
