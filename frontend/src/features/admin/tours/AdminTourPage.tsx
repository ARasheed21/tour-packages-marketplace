import { useState } from "react";
import { z } from "zod";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Quote } from "@/components/ui/section";
import { FeatureAnswers } from "@/features/provider/tours/TourFeatures";
import { TourFacts } from "@/features/provider/tours/TourFacts";
import { Gallery } from "@/features/tours/components/Gallery";
import { tourPath } from "@/features/tours/paths";
import { formatMoment } from "@/lib/format";
import { useDocumentTitle } from "@/lib/use-document-title";

import {
  type AdminTour,
  approveTour,
  changeTour,
  keepOne,
  rejectTour,
  type TourAction,
  tourQuery,
} from "../api";
import { OnePage, OneTitle, Related, StatusCard, TextLink } from "../components/OnePage";
import { listPath, onePath } from "../paths";
import { useDecision } from "../use-decision";
import { AdminTourBadges } from "./AdminTourRow";
import { adminTourText } from "./status";

export function AdminTourPage() {
  return (
    <OnePage query={tourQuery} what="tour" list={{ to: listPath("tours"), label: "Tours" }}>
      {(tour) => <Tour tour={tour} />}
    </OnePage>
  );
}

function Tour({ tour }: { tour: AdminTour }) {
  useDocumentTitle(tour.title);
  const { queryClient, status, dialog } = useDecision();
  // The version the admin has in front of them. Only that one can be approved.
  const [seen, setSeen] = useState(tour.submitted_at);
  const { id, title, provider } = tour;
  const waiting = tour.status === "pending_review";
  const live = tour.status === "published";
  const sentAgain = waiting && tour.submitted_at !== seen;
  const approved = provider.approval_status === "approved";
  const providerPage = onePath("providers", provider.id);

  const keep = (changed: AdminTour) => keepOne(queryClient, "tours", changed);
  const change = (action: TourAction) => async () => keep(await changeTour(id, action));

  return (
    <>
      <OneTitle title={title}>
        By <TextLink to={providerPage}>{provider.business_name}</TextLink>
        {waiting && tour.submitted_at ? `, sent ${formatMoment(tour.submitted_at)}` : ""}
      </OneTitle>
      <div className="grid gap-5">
        {sentAgain ? (
          <Alert tone="info">
            <p>
              The provider sent this tour again after you opened the page. You now see the new
              version, so read it once more before you decide.
            </p>
            <Button
              variant="outline"
              className="mt-3"
              onClick={() => {
                setSeen(tour.submitted_at);
                status.current?.focus();
              }}
            >
              I have read the new version
            </Button>
          </Alert>
        ) : null}
        <StatusCard
          ref={status}
          badge={<AdminTourBadges tour={tour} />}
          text={adminTourText(tour.status)}
          actions={
            <>
              <ActionDialog
                {...dialog}
                label="Approve"
                confirmLabel="Approve tour"
                button={{ variant: "primary" }}
                offered={waiting && approved && !sentAgain}
                title="Approve this tour?"
                description="Travelers can find it at once, and book it as soon as it has open dates."
                explain={{
                  PROVIDER_NOT_APPROVED: `${provider.business_name} isn't approved any more. Approve the provider first.`,
                }}
                run={async () => keep(await approveTour(id, seen))}
              />
              <ActionDialog
                {...dialog}
                label="Ask for changes"
                confirmLabel="Send back"
                offered={waiting && !sentAgain}
                title="Ask for changes?"
                description="The tour goes back to the provider, who can change it and send it again."
                field={{
                  name: "reason",
                  label: "What has to change",
                  hint: "The provider reads it.",
                  schema: z
                    .string()
                    .trim()
                    .min(1, "Write what has to change.")
                    .max(1000, "Use at most 1000 characters."),
                  input: <Textarea rows={4} />,
                }}
                run={async (reason) => keep(await rejectTour(id, reason))}
              />
              <ActionDialog
                {...dialog}
                label="Feature"
                confirmLabel="Feature tour"
                offered={live && !tour.is_featured}
                title="Feature this tour?"
                description="The home page shows the three most popular of the featured tours."
                run={change("feature")}
              />
              <ActionDialog
                {...dialog}
                label="Stop featuring"
                offered={live && tour.is_featured}
                title="Stop featuring this tour?"
                description="It leaves the home page, and stays in the list of tours."
                run={change("unfeature")}
              />
              <ActionDialog
                {...dialog}
                label="Hide"
                confirmLabel="Hide tour"
                danger
                offered={live || tour.status === "unpublished"}
                title="Hide this tour?"
                description="Travelers can't see it any more, and the provider can't bring it back. Bookings stay as they are."
                run={change("hide")}
              />
              <ActionDialog
                {...dialog}
                label="Restore"
                confirmLabel="Restore tour"
                button={{ variant: "primary" }}
                offered={tour.status === "hidden"}
                title="Restore this tour?"
                description="It goes back to the provider, offline. It comes to you for review again before travelers see it."
                run={change("restore")}
              />
              <ActionDialog
                {...dialog}
                label="Archive"
                confirmLabel="Archive tour"
                danger
                offered={tour.status !== "archived"}
                title="Archive this tour for good?"
                description="Nobody can change it or bring it back, not even you. Bookings stay as they are."
                run={change("archive")}
              />
            </>
          }
        >
          {waiting && !approved ? (
            <p className="mt-4 max-w-prose text-sm">
              {provider.business_name} isn&apos;t approved, so this tour can&apos;t go live.{" "}
              <TextLink to={providerPage}>Open the provider</TextLink>
            </p>
          ) : null}
          {tour.rejection_reason ? (
            <Quote title="What the provider was asked to change">{tour.rejection_reason}</Quote>
          ) : null}
        </StatusCard>

        <Gallery images={tour.images} title={title} />
        <TourFacts tour={tour} />
        <FeatureAnswers tour={tour} />

        <Related
          links={[
            ...(live ? ([[tourPath(tour), "Open the public page"]] as const) : []),
            [listPath("bookings", { tour: id }), "Bookings of this tour"],
            [listPath("reviews", { tour: id }), "Reviews of this tour"],
            [listPath("audit-log", { type: "tour", entity: id }), "History"],
          ]}
        />
      </div>
    </>
  );
}
