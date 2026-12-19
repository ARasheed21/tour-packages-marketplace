import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";

import { ApiError, isTemporary } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { FormField } from "@/components/ui/form-field";
import { Input, Textarea } from "@/components/ui/input";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { Modal } from "@/components/ui/modal";
import { Select } from "@/components/ui/select";
import { Quote } from "@/components/ui/section";
import { applyApiError } from "@/lib/form-errors";

import { type AnnouncementInput, forgetAll, publishAnnouncement } from "../api";
import { AUDIENCES } from "./labels";

const FIELDS = ["title", "body", "audience"] as const;
const schema = z.object({
  title: z.string().trim().min(1, "Enter a title.").max(120, "Use at most 120 characters."),
  body: z.string().trim().min(1, "Enter a message.").max(2000, "Use at most 2,000 characters."),
  audience: z.string().pipe(z.enum(["all", "travelers", "providers"], "Choose who gets it.")),
});
type FormInput = z.input<typeof schema>;

const EMPTY: FormInput = { title: "", body: "", audience: "" };

function audienceName(audience: AnnouncementInput["audience"]): string {
  return AUDIENCES.find(([value]) => value === audience)?.[1] ?? audience;
}

/** A message to everyone in an audience. It can't be taken back, so a window asks first. */
export function AnnouncementForm() {
  const queryClient = useQueryClient();
  const form = useForm<FormInput, unknown, AnnouncementInput>({
    resolver: zodResolver(schema),
    defaultValues: EMPTY,
  });
  const { errors, isDirty } = form.formState;
  const [asking, setAsking] = useState<AnnouncementInput | null>(null);
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [sentTo, setSentTo] = useState<string | null>(null);
  const done = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);

  const send = async (announcement: AnnouncementInput) => {
    setProblem(null);
    setSending(true);
    try {
      await publishAnnouncement(announcement);
      form.reset(EMPTY);
      setSentTo(audienceName(announcement.audience));
      setAsking(null);
      forgetAll(queryClient);
    } catch (error) {
      if (isTemporary(error)) {
        // Sending it again could tell everyone twice.
        setProblem(
          "The answer got lost, so it may have been sent. Look in the audit log before you try again.",
        );
        return;
      }
      setProblem(applyApiError(error, form.setError, FIELDS));
      // The complaints are next to the fields, behind the window.
      if (error instanceof ApiError && error.code === "VALIDATION_ERROR") setAsking(null);
    } finally {
      setSending(false);
    }
  };

  return (
    <Card className="max-w-2xl p-5 sm:p-6">
      <LeaveGuard when={isDirty} description="Your announcement is not sent yet." />
      <form
        noValidate
        className="grid gap-5"
        onSubmit={form.handleSubmit((announcement) => {
          setProblem(null);
          setSentTo(null);
          setAsking(announcement);
        })}
      >
        {sentTo ? (
          <Alert ref={done} tabIndex={-1} tone="success">
            {`The announcement is on its way to ${sentTo}.`}
          </Alert>
        ) : null}
        {problem && !asking ? <Alert tone="danger">{problem}</Alert> : null}
        <FormField label="Title" error={errors.title?.message}>
          <Input maxLength={120} {...form.register("title")} />
        </FormField>
        <FormField
          label="Message"
          hint="Plain text, up to 2,000 characters. It arrives in people's notifications on this site, not by email."
          error={errors.body?.message}
        >
          <Textarea rows={6} maxLength={2000} {...form.register("body")} />
        </FormField>
        <FormField label="Who gets it" error={errors.audience?.message}>
          <Select className="max-w-xs" {...form.register("audience")}>
            <option value="">Choose</option>
            {AUDIENCES.map(([value, name]) => (
              <option key={value} value={value}>
                {name.charAt(0).toUpperCase() + name.slice(1)}
              </option>
            ))}
          </Select>
        </FormField>
        <div>
          <Button ref={button} type="submit">
            Send announcement
          </Button>
        </div>
      </form>
      <Modal
        open={asking !== null}
        onOpenChange={(open) => {
          // Closing the window would not stop an answer that is on its way.
          if (!open && !sending) setAsking(null);
        }}
        onClosed={() => (done.current ?? button.current)?.focus()}
        title={`Send to ${asking ? audienceName(asking.audience) : ""}?`}
        description="It arrives within seconds and can't be changed or taken back."
      >
        {asking ? (
          <div className="grid gap-4">
            <Quote title={asking.title}>{asking.body}</Quote>
            {problem ? <Alert tone="danger">{problem}</Alert> : null}
            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
              <Button variant="ghost" disabled={sending} onClick={() => setAsking(null)}>
                Not now
              </Button>
              <Button loading={sending} onClick={() => void send(asking)}>
                {`Send to ${audienceName(asking.audience)}`}
              </Button>
            </div>
          </div>
        ) : null}
      </Modal>
    </Card>
  );
}
