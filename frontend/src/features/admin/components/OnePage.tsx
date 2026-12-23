import { useQuery } from "@tanstack/react-query";
import { SearchX } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { Link, useParams } from "react-router";

import { BackLink } from "@/components/ui/back-link";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LoadOne } from "@/components/ui/load-one";
import { EmptyState } from "@/components/ui/states";
import { mailto } from "@/lib/mail";
import { isUuid } from "@/lib/uuid";
import { useDocumentTitle } from "@/lib/use-document-title";

import type { oneQuery } from "../api";

interface OnePageProps<T> {
  query: (id: string) => ReturnType<typeof oneQuery<T>>;
  /** Such as "provider". */
  what: string;
  /** The list it belongs to. */
  list: { to: string; label: string };
  children: (data: T) => ReactNode;
}

/** The page about the one thing named in the address. */
export function OnePage<T>(props: OnePageProps<T>) {
  const { id = "" } = useParams();
  return (
    <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6 sm:py-8 print:p-0">
      {isUuid(id) ? (
        <Loaded key={id} id={id} {...props} />
      ) : (
        <Gone what={props.what} list={props.list} />
      )}
    </div>
  );
}

function Loaded<T>({ id, query, what, list, children }: OnePageProps<T> & { id: string }) {
  return (
    <LoadOne query={useQuery(query(id))} what={what} gone={<Gone what={what} list={list} />}>
      {(data) => (
        <>
          <BackLink to={list.to}>{list.label}</BackLink>
          {children(data)}
        </>
      )}
    </LoadOne>
  );
}

function Gone({ what, list }: { what: string; list: { to: string; label: string } }) {
  useDocumentTitle("Not found");
  return (
    <EmptyState
      icon={<SearchX aria-hidden />}
      title={`We couldn't find this ${what}`}
      action={
        <Button asChild>
          <Link to={list.to}>See all {list.label.toLowerCase()}</Link>
        </Button>
      }
    >
      The address may be mistyped.
    </EmptyState>
  );
}

export function OneTitle({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="mt-2 mb-6 min-w-0">
      <h1 className="text-[clamp(1.35rem,2.5vw,1.75rem)] leading-tight font-bold wrap-anywhere">
        {title}
      </h1>
      {children ? <p className="mt-1 wrap-anywhere text-muted-foreground">{children}</p> : null}
    </div>
  );
}

/** Where the thing stands, what that means, and what an admin can do about it. */
export function StatusCard({
  ref,
  badge,
  text,
  actions,
  children,
}: {
  ref: Ref<HTMLDivElement>;
  badge: ReactNode;
  text: string;
  actions: ReactNode;
  /** What somebody wrote about it, such as a reason. */
  children?: ReactNode;
}) {
  return (
    <Card className="p-5 sm:p-6">
      <div ref={ref} tabIndex={-1} className="focus:outline-none">
        <div className="flex flex-wrap gap-2">{badge}</div>
        <p className="mt-3 max-w-prose">{text}</p>
      </div>
      {children}
      <div className="mt-5 flex flex-wrap gap-3 empty:hidden">{actions}</div>
    </Card>
  );
}

const TEXT_LINK =
  "rounded-control font-medium text-primary underline underline-offset-4 wrap-anywhere";

/** Links to the lists that belong to this thing. */
export function Related({ links }: { links: readonly (readonly [to: string, text: string])[] }) {
  return (
    <ul className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
      {links.map(([to, text]) => (
        <li key={to}>
          <TextLink to={to}>{text}</TextLink>
        </li>
      ))}
    </ul>
  );
}

export function TextLink({ to, children }: { to: string; children: string }) {
  return (
    <Link to={to} className={TEXT_LINK}>
      {children}
    </Link>
  );
}

export function MailLink({ email }: { email: string }) {
  return (
    <a href={mailto(email)} className={TEXT_LINK}>
      {email}
    </a>
  );
}
