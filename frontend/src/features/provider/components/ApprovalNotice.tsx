import { useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { Link, useLocation } from "react-router";

import { ActionDialog } from "@/components/ui/action-dialog";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Quote } from "@/components/ui/section";

import { keepProfile, type Profile, profileQuery, resubmitProfile } from "../api";
import { PROFILE } from "../paths";

/** Where the provider's application stands, when it isn't approved. */
export function ApprovalNotice({ profile }: { profile: Profile }) {
  const queryClient = useQueryClient();
  const { pathname } = useLocation();
  // Takes the keyboard focus after sending again, when the button is gone.
  const text = useRef<HTMLDivElement>(null);
  const status = profile.approval_status;
  if (status === "approved") return null;
  return (
    <div ref={text} tabIndex={-1} className="focus:outline-none">
      <Alert tone={status === "pending" ? "info" : "danger"}>
        {status === "pending" ? (
          <>
            <p className="font-semibold">Waiting for approval</p>
            <p>
              Our team is reviewing your business. Once it is approved, you can create tours and
              take bookings here. A complete business profile helps.
            </p>
          </>
        ) : status === "rejected" ? (
          <>
            <p className="font-semibold">Your business was not approved</p>
            <p>Change what is missing in your business profile, then send it again.</p>
            {profile.rejection_reason ? (
              <Quote title="What our team wrote">{profile.rejection_reason}</Quote>
            ) : null}
          </>
        ) : (
          <>
            <p className="font-semibold">Your business is suspended</p>
            <p>
              Travelers can't see your tours, and nothing can be changed here. Contact our team to
              resolve it.
            </p>
          </>
        )}
        {status === "suspended" ? null : (
          <div className="mt-3 flex flex-wrap gap-3 empty:hidden">
            {pathname === PROFILE ? null : (
              <Button asChild variant="outline" size="sm">
                <Link to={PROFILE}>Open business profile</Link>
              </Button>
            )}
            <ActionDialog
              label="Send again"
              button={{ variant: "primary", size: "sm" }}
              offered={status === "rejected"}
              title="Send your business for approval again?"
              description="Our team looks at your business profile as it is saved now."
              run={async () => keepProfile(queryClient, await resubmitProfile())}
              onRefused={() =>
                void queryClient.invalidateQueries({ queryKey: profileQuery.queryKey })
              }
              onClosed={() => text.current?.focus()}
            />
          </div>
        )}
      </Alert>
    </div>
  );
}
