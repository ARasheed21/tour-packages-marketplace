import type { ReactNode } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useDocumentTitle } from "@/lib/use-document-title";

function StatusPage({
  code,
  title,
  children,
}: {
  code: string;
  title: string;
  children: ReactNode;
}) {
  useDocumentTitle(title);
  return (
    <div className="mx-auto flex max-w-lg flex-col items-center px-4 py-20 text-center">
      <p className="text-6xl font-bold text-primary/55" aria-hidden>
        {code}
      </p>
      <h1 className="mt-2 text-2xl font-bold">{title}</h1>
      <p className="mt-2 text-muted-foreground">{children}</p>
      <Button asChild className="mt-6">
        <Link to="/">Go to the home page</Link>
      </Button>
    </div>
  );
}

export function NotFoundPage() {
  return (
    <StatusPage code="404" title="Page not found">
      The address may be mistyped, or the page has moved.
    </StatusPage>
  );
}

export function ForbiddenPage() {
  return (
    <StatusPage code="403" title="Not available for your account">
      This page belongs to another kind of account. Your own pages are in the account menu.
    </StatusPage>
  );
}
