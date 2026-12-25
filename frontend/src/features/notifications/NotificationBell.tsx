import * as DropdownMenu from "@radix-ui/react-dropdown-menu";
import { Bell } from "lucide-react";
import { Link } from "react-router";

import { errorMessage } from "@/api/errors";
import { Skeleton } from "@/components/ui/states";
import { formatAgo } from "@/lib/format";

import {
  INBOX,
  linkOf,
  type Notification,
  useMarkAllRead,
  useMarkRead,
  useNotifications,
  useUnreadCount,
} from "./api";
import { UnreadDot } from "./UnreadDot";

const SHOWN = 8;
const ITEM = "rounded-control outline-none data-highlighted:bg-primary-soft";
const ACTION = `${ITEM} px-3 py-2 text-sm font-semibold text-primary`;

/** The bell in the header: how many are unread, and the latest few. For signed-in people. */
export function NotificationBell() {
  const count = useUnreadCount().data ?? 0;
  const markAll = useMarkAllRead();
  const markRead = useMarkRead();
  const shown = count > 9 ? "9+" : count;
  return (
    // Not modal, like the account menu: the rest of the page stays there for screen readers.
    <DropdownMenu.Root
      modal={false}
      onOpenChange={(open) => {
        if (open) markAll.reset();
      }}
    >
      <DropdownMenu.Trigger
        // The same words as on screen, as WCAG 2.5.3 asks for.
        aria-label={count ? `Notifications, ${shown} unread` : "Notifications"}
        className="relative grid size-[42px] place-items-center rounded-full text-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2 data-[state=open]:bg-primary-soft over-hero:text-white over-hero:hover:bg-white/15 over-hero:focus-visible:outline-white over-hero:data-[state=open]:bg-white/15"
      >
        <Bell className="size-5" aria-hidden />
        {count ? (
          <span className="absolute top-0 right-0 grid h-5 min-w-5 place-items-center rounded-full border-2 border-surface bg-primary px-1 text-[0.6875rem] leading-none font-semibold text-accent">
            {shown}
          </span>
        ) : null}
      </DropdownMenu.Trigger>
      <DropdownMenu.Content
        align="end"
        sideOffset={8}
        collisionPadding={8}
        className="z-50 flex max-h-(--radix-dropdown-menu-content-available-height) w-[min(24rem,calc(100vw-1rem))] flex-col rounded-[14px] bg-surface p-1.5 shadow-menu"
      >
        <div className="flex items-center justify-between gap-3 pl-3">
          <p className="text-sm font-semibold text-heading">Notifications</p>
          <DropdownMenu.Item
            disabled={count === 0 || markAll.isPending}
            onSelect={(event) => {
              event.preventDefault();
              markAll.mutate();
            }}
            className={`${ACTION} cursor-pointer data-disabled:cursor-default data-disabled:text-muted-foreground`}
          >
            Mark all as read
          </DropdownMenu.Item>
        </div>
        {markAll.isError ? <Problem error={markAll.error} /> : null}
        <DropdownMenu.Separator className="my-1 h-px shrink-0 bg-border" />
        <div className="min-h-0 overflow-y-auto">
          <Latest onRead={(id) => markRead.mutate(id)} />
        </div>
        <DropdownMenu.Separator className="my-1 h-px shrink-0 bg-border" />
        <DropdownMenu.Item asChild>
          <Link to={INBOX} className={`${ACTION} text-center`}>
            See all
          </Link>
        </DropdownMenu.Item>
      </DropdownMenu.Content>
    </DropdownMenu.Root>
  );
}

/** Loaded when the menu opens. */
function Latest({ onRead }: { onRead: (id: string) => void }) {
  const query = useNotifications({ unread: false });
  if (query.isPending) {
    return (
      <div role="status" className="grid gap-2 p-3">
        <span className="sr-only">Loading the notifications</span>
        <Skeleton className="h-10" />
        <Skeleton className="h-10" />
      </div>
    );
  }
  if (!query.data) return <Problem error={query.error} />;
  const latest = query.data.pages.flatMap((page) => page.items).slice(0, SHOWN);
  if (!latest.length)
    return <p className="px-3 py-6 text-center text-sm text-muted-foreground">Nothing here yet.</p>;
  return latest.map((notification) => (
    <LatestItem key={notification.id} notification={notification} onRead={onRead} />
  ));
}

function LatestItem({
  notification,
  onRead,
}: {
  notification: Notification;
  onRead: (id: string) => void;
}) {
  const { id, title, body, created_at, read_at } = notification;
  return (
    <DropdownMenu.Item
      asChild
      textValue={title}
      onSelect={() => {
        if (!read_at) onRead(id);
      }}
    >
      {/* Without a page of its own, the inbox has the whole text. */}
      <Link to={linkOf(notification) ?? INBOX} className={`${ITEM} flex gap-3 px-3 py-2.5 text-sm`}>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-semibold text-foreground">{title}</span>
          <span className="block truncate text-muted-foreground">{body}</span>
          <time dateTime={created_at} className="text-xs text-muted-foreground">
            {formatAgo(created_at)}
          </time>
        </span>
        {read_at ? null : <UnreadDot />}
      </Link>
    </DropdownMenu.Item>
  );
}

function Problem({ error }: { error: unknown }) {
  return (
    <p role="alert" className="px-3 py-2 text-sm text-danger">
      {errorMessage(error)}
    </p>
  );
}
