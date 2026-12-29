import { useEffect, useState } from "react";
import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { Button } from "@/components/ui/button";
import { PageSpinner } from "@/components/ui/spinner";
import { reportCrash } from "@/lib/crash-reports";
import { noteReload, reload, shouldReload } from "@/lib/new-version";

import { NotFoundPage } from "./StatusPage";

/**
 * Shown instead of a blank page when a page breaks, or when a page's code can't be downloaded
 * (for example right after a new version went live). In the second case the page first reloads
 * once by itself.
 */
export function RouteError() {
  const error = useRouteError();
  const [reloads] = useState(() => shouldReload(error));
  const missing = isRouteErrorResponse(error) && error.status === 404;
  useEffect(() => {
    if (missing) return;
    if (reloads) {
      noteReload();
      reload();
    } else {
      reportCrash("page", error);
    }
  }, [reloads, missing, error]);
  if (reloads) return <PageSpinner label="Loading the newest version" />;
  if (missing) return <NotFoundPage />;
  return (
    <div
      role="alert"
      className="mx-auto flex max-w-lg flex-col items-center px-4 py-20 text-center"
    >
      <h1 className="text-2xl font-bold">This page didn't load</h1>
      <p className="mt-2 text-muted-foreground">
        Reload the page to try again. If it keeps happening, come back in a few minutes.
      </p>
      <div className="mt-6 flex gap-3">
        <Button onClick={() => window.location.reload()}>Reload</Button>
        <Button asChild variant="outline">
          <Link to="/">Home page</Link>
        </Button>
      </div>
    </div>
  );
}
