import { useEffect, useRef, useState } from "react";

import { googleNonce } from "@/auth/api";

import { GOOGLE_CLIENT_ID, loadGoogle } from "./gis";

/**
 * Google's own button. It asks the API for a one-time value first, so it shows nothing while
 * Google sign-in is off there, or when Google's script can't load (an ad blocker, no network).
 */
export function GoogleButton({
  onCredential,
  text = "continue_with",
  context = "signin",
  onUnavailable,
}: {
  onCredential: (credential: string) => void;
  text?: "continue_with" | "signin_with" | "signup_with";
  context?: "signin" | "signup" | "use";
  /** Google sign-in can't be offered here: the page can leave out what goes with the button. */
  onUnavailable?: () => void;
}) {
  const slot = useRef<HTMLDivElement>(null);
  const callback = useRef(onCredential);
  const gone = useRef(onUnavailable);
  useEffect(() => {
    callback.current = onCredential;
    gone.current = onUnavailable;
  });
  const [shown, setShown] = useState(true);

  useEffect(() => {
    const run = { cancelled: false };
    const hide = () => {
      if (run.cancelled) return;
      setShown(false);
      gone.current?.();
    };
    void (async () => {
      if (!GOOGLE_CLIENT_ID) return hide();
      try {
        const nonce = await googleNonce();
        if (!nonce) return hide();
        const google = await loadGoogle();
        if (run.cancelled || !slot.current) return;
        google.initialize({
          client_id: GOOGLE_CLIENT_ID,
          nonce,
          context,
          ux_mode: "popup",
          use_fedcm_for_button: true,
          callback: (response) => {
            if (response.credential) callback.current(response.credential);
          },
        });
        google.renderButton(slot.current, {
          theme: "outline",
          size: "large",
          text,
          shape: "rectangular",
          logo_alignment: "center",
          width: Math.min(slot.current.offsetWidth || 400, 400),
        });
      } catch {
        hide();
      }
    })();
    return () => {
      run.cancelled = true;
    };
  }, [context, text]);

  if (!shown) return null;
  return <div ref={slot} className="flex min-h-11 justify-center" data-testid="google-button" />;
}
