import { useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { type Ref, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { LeaveGuard } from "@/components/ui/leave-guard";
import { Quote } from "@/components/ui/section";
import { tourPath } from "@/features/tours/paths";
import { useDocumentTitle } from "@/lib/use-document-title";

import {
  deleteTour,
  forgetTourLists,
  keepTour,
  type OwnTour,
  ownTourQuery,
  unpublishTour,
} from "../api";
import { ownToursPath } from "../paths";
import { useCanSell } from "../use-profile";
import { OwnTourFrame } from "./OwnTour";
import { isEditable, tourStatusText } from "./status";
import { TourCancellation } from "./TourCancellation";
import { TourEditor } from "./TourEditor";
import { TourFacts } from "./TourFacts";
import { TourFeatures } from "./TourFeatures";
import { TourPhotos } from "./TourPhotos";
import { TourPrice } from "./TourPrice";
import { type FeatureChoices, useFeatureChoices } from "./use-feature-choices";

export function OwnTourPage() {
  return <OwnTourFrame>{(tour) => <Manage tour={tour} />}</OwnTourFrame>;
}

function Manage({ tour }: { tour: OwnTour }) {
  useDocumentTitle(tour.title);
  const editable = useCanSell() && isEditable(tour);
  const [unsaved, setUnsaved] = useState(false);
  const features = useFeatureChoices(tour);
  const status = useRef<HTMLDivElement>(null);
  const focusStatus = () => status.current?.focus();
  return (
    <div className="grid gap-6">
      <StatusCard tour={tour} ref={status} onChanged={focusStatus} />
      {editable || unsaved ? (
        <TourEditor
          tour={tour}
          locked={!editable}
          features={features}
          onUnsaved={setUnsaved}
          onSent={focusStatus}
        />
      ) : (
        <LockedTour tour={tour} features={features} />
      )}
    </div>
  );
}

/** Where the tour stands, and the steps that change that. */
function StatusCard({
  tour,
  ref,
  onChanged,
}: {
  tour: OwnTour;
  /** Takes the keyboard focus after a change, when the button is gone. */
  ref: Ref<HTMLDivElement>;
  onChanged: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const canSell = useCanSell();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["provider"] });
  return (
    <Card className="p-5 sm:p-6">
      <div ref={ref} tabIndex={-1} className="focus:outline-none">
        <p className="max-w-prose">{tourStatusText(tour.status)}</p>
      </div>
      {tour.rejection_reason ? (
        <Quote title="What our team wrote">{tour.rejection_reason}</Quote>
      ) : null}
      <div className="mt-4 flex flex-wrap gap-3 empty:hidden">
        {canSell && tour.status === "published" ? (
          <Button asChild variant="outline">
            <Link to={tourPath(tour)}>
              <ExternalLink aria-hidden />
              See it as travelers do
            </Link>
          </Button>
        ) : null}
        <ActionDialog
          label="Take offline"
          offered={canSell && tour.status === "published"}
          title="Take this tour offline?"
          description="Travelers can't find or book it until our team has approved it again. Bookings you already have stay."
          keepLabel="Keep it live"
          run={async () => keepTour(queryClient, await unpublishTour(tour.id))}
          onRefused={refresh}
          onClosed={onChanged}
        />
        <ActionDialog
          label="Delete draft"
          danger
          offered={canSell && tour.status === "draft"}
          title="Delete this draft?"
          description={`${tour.title}, with its photos and dates. This can't be undone.`}
          keepLabel="Keep draft"
          run={async () => {
            await deleteTour(tour.id);
            await navigate(ownToursPath(), { replace: true, state: { leaveFreely: true } });
            queryClient.removeQueries({ queryKey: ownTourQuery(tour.id).queryKey });
            forgetTourLists(queryClient);
          }}
          onRefused={refresh}
          onClosed={onChanged}
        />
      </div>
    </Card>
  );
}

/** The details without a form, and what can change while the tour is live. */
function LockedTour({ tour, features }: { tour: OwnTour; features: FeatureChoices }) {
  const live = tour.status === "published";
  return (
    <>
      <LeaveGuard when={features.unsaved} />
      {live ? <TourPrice tour={tour} /> : null}
      <TourFacts tour={tour} withPolicy={false} withPrice={!live} />
      <TourFeatures tour={tour} choices={features} />
      <TourCancellation tour={tour} />
      {tour.images.length ? <TourPhotos tour={tour} editable={false} /> : null}
    </>
  );
}
