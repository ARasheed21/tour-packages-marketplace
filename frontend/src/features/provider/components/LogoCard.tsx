import { useQueryClient } from "@tanstack/react-query";
import { ImagePlus, Store } from "lucide-react";
import { type ChangeEvent, useRef, useState } from "react";

import { errorMessage } from "@/api/errors";
import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { uploadMedia } from "@/features/media/upload";

import { keepProfile, type Profile, updateProfile } from "../api";

/** The logo of the business. Each change is saved at once, apart from the form. */
export function LogoCard({ profile }: { profile: Profile }) {
  const queryClient = useQueryClient();
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [news, setNews] = useState("");
  const picker = useRef<HTMLInputElement>(null);
  const choose = useRef<HTMLButtonElement>(null);
  const editable = profile.approval_status !== "suspended";

  const upload = async (file: File) => {
    setProblem(null);
    setNews("");
    setSending(true);
    try {
      const { id } = await uploadMedia(file, "provider_logo");
      keepProfile(queryClient, await updateProfile({ logo_media_id: id }));
      setNews("Your logo is saved.");
    } catch (error) {
      setProblem(`The logo was not saved. ${errorMessage(error)}`);
    } finally {
      setSending(false);
    }
  };

  const onPick = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    // So the same file can be chosen again after a failure.
    event.target.value = "";
    if (file) void upload(file);
  };

  return (
    <section aria-labelledby="logo-title">
      <Card className="p-5 sm:p-6">
        <div className="flex flex-wrap items-center gap-4">
          {profile.logo_url ? (
            <img
              src={profile.logo_url}
              alt="Your logo"
              className="size-20 shrink-0 rounded-button border border-border object-contain"
            />
          ) : (
            <div
              aria-hidden
              className="grid size-20 shrink-0 place-items-center rounded-button border border-dashed border-input text-muted-foreground"
            >
              <Store className="size-8" strokeWidth={1.5} />
            </div>
          )}
          <div className="min-w-48 flex-1">
            <h2 id="logo-title" className="text-lg font-semibold">
              Logo
            </h2>
            {editable ? (
              <p className="mt-0.5 text-sm text-muted-foreground">
                JPEG, PNG or WebP. A square picture works best: the edges of others are cut off. It
                is saved at once.
              </p>
            ) : null}
          </div>
          {editable ? (
            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={picker}
                type="file"
                accept="image/jpeg,image/png,image/webp"
                hidden
                aria-label="Logo file"
                onChange={onPick}
              />
              <Button
                ref={choose}
                type="button"
                variant="outline"
                loading={sending}
                onClick={() => picker.current?.click()}
              >
                <ImagePlus aria-hidden />
                {profile.logo_url ? "Change logo" : "Add a logo"}
              </Button>
              {profile.logo_url && !sending ? (
                <ActionDialog
                  label="Remove"
                  confirmLabel="Remove logo"
                  danger
                  button={{
                    variant: "ghost",
                    size: "sm",
                    className: "px-2 text-danger",
                    "aria-label": "Remove the logo",
                  }}
                  title="Remove your logo?"
                  description="Travelers don't see it on your tours any more. You can add it again from your device."
                  keepLabel="Keep logo"
                  run={async () => {
                    setProblem(null);
                    keepProfile(queryClient, await updateProfile({ logo_media_id: null }));
                    setNews("Your logo is removed.");
                  }}
                  onClosed={() => choose.current?.focus()}
                />
              ) : null}
            </div>
          ) : null}
        </div>
        <p role="status" className="mt-3 text-sm font-medium empty:hidden">
          {sending ? "Sending the logo…" : news}
        </p>
        {problem ? (
          <Alert tone="danger" className="mt-4">
            {problem}
          </Alert>
        ) : null}
      </Card>
    </section>
  );
}
