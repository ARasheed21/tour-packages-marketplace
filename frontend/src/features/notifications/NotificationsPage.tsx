import { Bell, CheckCheck, Settings } from "lucide-react";
import { useRef } from "react";
import { Link, useSearchParams } from "react-router";

import { errorMessage } from "@/api/errors";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { FilterLinks } from "@/components/ui/filter-links";
import { InfiniteList } from "@/components/ui/infinite-list";
import { EmptyState } from "@/components/ui/states";
import { formatAgo, formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";
import { DashboardShell } from "@/pages/DashboardShell";

import {
  INBOX,
  linkOf,
  type Notification,
  SETTINGS,
  useMarkAllRead,
  useMarkRead,
  useNotifications,
  useUnreadCount,
} from "./api";
import { UnreadDot } from "./UnreadDot";

const UNREAD = `${INBOX}?show=unread`;

export function NotificationsPage() {
  useDocumentTitle("Notifications");
  const [params] = useSearchParams();
  const unread = params.get("show") === "unread";
  const query = useNotifications({ unread });
  const count = useUnreadCount().data;
  const markRead = useMarkRead();
  const markAll = useMarkAllRead();
  // The button that was pressed is gone afterwards, so the keyboard goes on from here.
  const status = useRef<HTMLParagraphElement>(null);
  const onSuccess = () => status.current?.focus();
  const problem = markRead.error ?? markAll.error;

  return (
    <DashboardShell
      title="Notifications"
      description="What happened with your bookings, tours and account, newest first."
      action={
        <Button asChild variant="outline">
          <Link to={SETTINGS}>
            <Settings aria-hidden />
            Email settings
          </Link>
        </Button>
      }
    >
      <FilterLinks
        label="Filter notifications"
        links={[
          { to: INBOX, text: "All", current: !unread },
          { to: UNREAD, text: "Unread", current: unread },
        ]}
      />
      {count === undefined ? null : (
        <div className="mb-3 flex min-h-9 flex-wrap items-center justify-between gap-x-4">
          <p
            ref={status}
            tabIndex={-1}
            role="status"
            className="text-sm text-muted-foreground focus:outline-none"
          >
            {count ? `${count.toLocaleString("en-US")} unread` : "Everything is read"}
          </p>
          {count ? (
            <Button
              variant="ghost"
              size="sm"
              className="text-primary"
              loading={markAll.isPending}
              onClick={() => {
                markRead.reset();
                markAll.mutate(undefined, { onSuccess });
              }}
            >
              <CheckCheck aria-hidden />
              Mark all as read
            </Button>
          ) : null}
        </div>
      )}
      {problem ? (
        <Alert tone="danger" className="mb-4">
          {errorMessage(problem)}
        </Alert>
      ) : null}
      <InfiniteList
        query={query}
        what="notifications"
        empty={
          unread ? (
            <EmptyState
              icon={<CheckCheck aria-hidden />}
              title="Nothing unread"
              action={
                <Button asChild variant="outline">
                  <Link to={INBOX}>Show all notifications</Link>
                </Button>
              }
            >
              You have seen everything.
            </EmptyState>
          ) : (
            <EmptyState icon={<Bell aria-hidden />} title="No notifications yet">
              When something happens that you should know about, you will read it here.
            </EmptyState>
          )
        }
      >
        {(notification) => (
          <InboxItem
            notification={notification}
            onOpen={() => markRead.mutate(notification.id)}
            onMark={() => {
              markAll.reset();
              markRead.mutate(notification.id, { onSuccess });
            }}
            marking={markRead.isPending && markRead.variables === notification.id}
          />
        )}
      </InfiniteList>
    </DashboardShell>
  );
}

/** One notification with its whole text. The title's link covers the card, when there is one. */
function InboxItem({
  notification,
  onOpen,
  onMark,
  marking,
}: {
  notification: Notification;
  onOpen: () => void;
  onMark: () => void;
  marking: boolean;
}) {
  const { title, body, created_at, read_at } = notification;
  const link = linkOf(notification);
  return (
    <article className="relative flex gap-3 rounded-card border border-border bg-surface p-4 text-sm shadow-card transition-shadow has-[h2>a]:hover:shadow-raised sm:px-5">
      <div className="min-w-0 flex-1">
        <h2 className="text-base font-semibold wrap-anywhere">
          {link ? (
            <Link
              to={link}
              onClick={() => {
                if (!read_at) onOpen();
              }}
              className="after:absolute after:inset-0 after:rounded-card focus-visible:outline-none focus-visible:after:outline-2 focus-visible:after:outline-offset-2 focus-visible:after:outline-ring"
            >
              {title}
            </Link>
          ) : (
            title
          )}
        </h2>
        <p className="mt-0.5 max-w-prose wrap-anywhere whitespace-pre-line">{body}</p>
        <div className="mt-2 flex min-h-9 flex-wrap items-center gap-x-4">
          <time
            dateTime={created_at}
            title={formatMoment(created_at)}
            className="text-xs text-muted-foreground"
          >
            {formatAgo(created_at)}
          </time>
          {read_at ? null : (
            <Button
              variant="ghost"
              size="sm"
              className="relative text-primary"
              aria-label={`Mark as read: ${title}`}
              loading={marking}
              onClick={onMark}
            >
              Mark as read
            </Button>
          )}
        </div>
      </div>
      {read_at ? null : <UnreadDot />}
    </article>
  );
}
