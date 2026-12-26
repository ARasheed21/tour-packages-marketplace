import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, CircleCheck, FileImage, Hourglass, Trash2 } from "lucide-react";
import { useRef } from "react";
import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Badge, type BadgeLook } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { FilterTabs } from "@/components/ui/filter-tabs";
import { ListPanel } from "@/components/ui/list-panel";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/states";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  type AdminMedia,
  forgetAll,
  type MediaStatus,
  mediaQuery,
  mediaUsageQuery,
  type RemovalReason,
  removeMedia,
} from "../api";
import { AdminList } from "../components/AdminList";
import { FilterBar, NarrowedTo, SelectFilter } from "../components/Filters";
import { TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useFilters } from "../use-filters";
import { FAILURE_LABEL, formatBytes, PURPOSE_LABEL, REASON_CHOICES, STATUS_LABEL } from "./labels";

const STATUSES: readonly MediaStatus[] = ["ready", "failed", "pending", "uploaded", "processing"];
const PURPOSES = ["tour_photo", "provider_logo", "avatar", "review_photo", "document"] as const;
const IN_USE = ["true", "false"] as const;

const LOOK: Record<MediaStatus, BadgeLook> = {
  pending: { Icon: Hourglass, tone: "neutral" },
  uploaded: { Icon: Hourglass, tone: "neutral" },
  processing: { Icon: Hourglass, tone: "neutral" },
  ready: { Icon: CircleCheck, tone: "success" },
  failed: { Icon: CircleAlert, tone: "danger" },
  deleted: { Icon: Trash2, tone: "neutral" },
};

export function MediaPage() {
  useDocumentTitle("Media");
  const queryClient = useQueryClient();
  const { pathWith, oneOf, id } = useFilters();
  const filter = {
    status: oneOf("status", STATUSES),
    purpose: oneOf("purpose", PURPOSES),
    attached: oneOf("in_use", IN_USE),
    owner: id("owner"),
  };
  const count = useRef<HTMLParagraphElement>(null);
  const onClosed = () => {
    forgetAll(queryClient);
    count.current?.focus();
  };
  return (
    <DashboardShell
      title="Media"
      description="Every photo and file people uploaded, and the storage they take."
    >
      <Usage />
      {filter.owner ? (
        <NarrowedTo to={pathWith({ owner: null })}>Uploads of one person</NarrowedTo>
      ) : null}
      <ListPanel>
        {" "}
        <FilterTabs
          label="Filter uploads"
          links={[null, ...STATUSES].map((status) => ({
            to: pathWith({ status }),
            text: status ? STATUS_LABEL[status] : "All",
            current: status === filter.status,
          }))}
        />
        <FilterBar>
          <SelectFilter
            name="purpose"
            label="Kind"
            value={filter.purpose}
            options={PURPOSES.map((purpose) => [purpose, PURPOSE_LABEL[purpose] ?? purpose])}
          />
          <SelectFilter
            name="in_use"
            label="In use"
            value={filter.attached}
            options={[
              ["true", "In use"],
              ["false", "Not in use"],
            ]}
            all="Either"
          />
        </FilterBar>
        <AdminList
          ref={count}
          query={useInfiniteQuery(mediaQuery(filter))}
          what={["upload", "uploads"]}
          narrowed={Object.values(filter).some(Boolean)}
          all={listPath("media")}
          none="Photos appear here once providers add them to their tours."
        >
          {(item) => <MediaRow item={item} onClosed={onClosed} />}
        </AdminList>
      </ListPanel>
    </DashboardShell>
  );
}

/** How much of the free storage is used, and by what. */
function Usage() {
  const { data } = useQuery(mediaUsageQuery);
  if (!data) return <Skeleton className="mb-6 h-36" />;
  const percent = Math.min(100, data.used_percent);
  const failed = data.purposes.reduce((sum, p) => sum + p.failed, 0);
  const waiting = data.purposes.reduce((sum, p) => sum + p.without_sizes, 0);
  return (
    <Card className="mb-6 p-5 sm:p-6">
      <h2 className="text-lg font-semibold">Storage</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        {formatBytes(data.used_bytes)} of {formatBytes(data.budget_bytes)} free storage used (
        {data.used_percent.toLocaleString("en-US")}%).
      </p>
      <div
        role="progressbar"
        aria-label="Storage used"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(percent)}
        className="mt-3 h-2.5 overflow-hidden rounded-full bg-muted"
      >
        <div
          className={percent >= 80 ? "h-full bg-danger" : "h-full bg-primary"}
          style={{ width: `${Math.max(percent, data.used_bytes ? 1 : 0)}%` }}
        />
      </div>
      {data.purposes.length ? (
        <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
          {data.purposes.map((p) => (
            <div key={p.purpose} className="flex justify-between gap-3">
              <dt>{PURPOSE_LABEL[p.purpose] ?? p.purpose}</dt>
              <dd className="text-muted-foreground">
                {p.count.toLocaleString("en-US")} · {formatBytes(p.bytes)}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {failed || waiting ? (
        <ul className="mt-4 grid gap-1 text-sm text-muted-foreground">
          {failed ? (
            <li>
              {failed === 1 ? "1 upload" : `${failed} uploads`} failed. They are removed after a
              day.
            </li>
          ) : null}
          {waiting ? (
            <li>
              {waiting === 1 ? "1 old photo is" : `${waiting} old photos are`} still waiting for
              their smaller sizes. The scheduled jobs make them.
            </li>
          ) : null}
        </ul>
      ) : null}
    </Card>
  );
}

function MediaRow({ item, onClosed }: { item: AdminMedia; onClosed: () => void }) {
  const kind = PURPOSE_LABEL[item.purpose] ?? item.purpose;
  const what = `${kind.replace(/s$/, "").toLowerCase()} from ${formatMoment(item.created_at)}`;
  return (
    <article className="flex gap-4 px-4 py-4 sm:px-5">
      <div className="grid size-20 shrink-0 place-items-center overflow-hidden rounded-button bg-muted text-muted-foreground">
        {item.preview_url ? (
          <img
            src={item.preview_url}
            alt=""
            loading="lazy"
            decoding="async"
            className="size-full object-cover"
          />
        ) : (
          <FileImage className="size-7" aria-hidden />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            <h2 className="text-[1.0625rem] leading-snug font-semibold">{kind}</h2>
            <p className="mt-1 text-sm wrap-anywhere text-muted-foreground">
              {formatMoment(item.created_at)}
              {item.size_bytes ? ` · ${formatBytes(item.size_bytes)}` : ""}
              {item.width && item.height ? ` · ${item.width} × ${item.height}` : ""}
            </p>
          </div>
          <Badge look={LOOK[item.status]}>{STATUS_LABEL[item.status]}</Badge>
        </div>
        <ul className="mt-2 grid gap-0.5 text-sm">
          {item.error_code ? (
            <li className="text-danger">{FAILURE_LABEL[item.error_code] ?? item.error_code}</li>
          ) : null}
          <li>
            <TextLink to={onePath("users", item.owner_id)}>Uploaded by this person</TextLink>
            {" · "}
            <TextLink to={listPath("media", { owner: item.owner_id })}>Their uploads</TextLink>
          </li>
          {item.attached_type === "tour" && item.attached_id ? (
            <li>
              In use on <TextLink to={onePath("tours", item.attached_id)}>a tour</TextLink>
            </li>
          ) : item.attached_type === "provider" && item.attached_id ? (
            <li>
              In use as the logo of{" "}
              <TextLink to={onePath("providers", item.attached_id)}>a provider</TextLink>
            </li>
          ) : item.attached_type ? (
            <li>In use ({item.attached_type})</li>
          ) : (
            <li className="text-muted-foreground">Not in use</li>
          )}
        </ul>
        {item.status !== "deleted" ? (
          <div className="mt-3">
            <ActionDialog<RemovalReason>
              label="Remove"
              confirmLabel="Remove upload"
              danger
              button={{ size: "sm", "aria-label": `Remove the ${what}` }}
              title="Remove this upload?"
              description={
                item.attached_type
                  ? "It disappears from where it is used at once, and its files are deleted within a few hours. This can't be undone."
                  : "Its files are deleted within a few hours. This can't be undone."
              }
              field={{
                name: "reason_code",
                label: "Reason",
                hint: "Saved in the audit log.",
                initial: "",
                schema: z.enum(REASON_CHOICES.map(([value]) => value) as [RemovalReason], {
                  error: "Choose a reason.",
                }),
                input: (
                  <Select>
                    <option value="">Choose a reason</option>
                    {REASON_CHOICES.map(([value, text]) => (
                      <option key={value} value={value}>
                        {text}
                      </option>
                    ))}
                  </Select>
                ),
              }}
              run={(reason) => removeMedia(item.id, reason)}
              onClosed={onClosed}
            />
          </div>
        ) : null}
      </div>
    </article>
  );
}
