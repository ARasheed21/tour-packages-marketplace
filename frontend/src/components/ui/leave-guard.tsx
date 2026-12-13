import { useEffect, useRef } from "react";
import { useBlocker } from "react-router";

import { Button } from "./button";
import { Modal } from "./modal";

function leavesFreely(state: unknown): boolean {
  return typeof state === "object" && state !== null && "leaveFreely" in state;
}

/**
 * Asks before typed changes are lost, by a link on this site or by closing the tab. A navigation
 * with the state `{ leaveFreely: true }` is not asked about, such as after deleting the thing.
 */
export function LeaveGuard({
  when,
  description = "What you changed on this page is not saved yet.",
}: {
  when: boolean;
  description?: string;
}) {
  // What was clicked, which gets the keyboard focus back when the person stays.
  const clicked = useRef<Element | null>(null);
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      when &&
      currentLocation.pathname !== nextLocation.pathname &&
      !leavesFreely(nextLocation.state),
  );

  useEffect(() => {
    if (blocker.state === "blocked") clicked.current = document.activeElement;
  }, [blocker.state]);

  useEffect(() => {
    if (!when) return;
    const ask = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, [when]);

  const stay = () => {
    if (blocker.state === "blocked") blocker.reset();
  };
  return (
    <Modal
      open={blocker.state === "blocked"}
      onOpenChange={(open) => {
        if (!open) stay();
      }}
      title="Leave without saving?"
      description={description}
      onClosed={() => {
        if (clicked.current instanceof HTMLElement) clicked.current.focus();
      }}
    >
      <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end sm:gap-3">
        <Button variant="ghost" onClick={() => blocker.state === "blocked" && blocker.proceed()}>
          Leave without saving
        </Button>
        <Button onClick={stay}>Stay here</Button>
      </div>
    </Modal>
  );
}
