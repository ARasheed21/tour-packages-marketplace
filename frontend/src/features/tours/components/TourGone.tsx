import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { useDocumentTitle } from "@/lib/use-document-title";

export function TourGone() {
  useDocumentTitle("Tour not available");
  return (
    <div className="mx-auto flex max-w-lg flex-col items-center px-4 py-20 text-center">
      <h1 className="text-2xl font-bold">This tour is not available</h1>
      <p className="mt-2 text-muted-foreground">
        The provider may have taken it offline, or the address is mistyped.
      </p>
      <Button asChild className="mt-6">
        <Link to="/tours">See all tours</Link>
      </Button>
    </div>
  );
}
