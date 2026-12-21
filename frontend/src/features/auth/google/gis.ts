/** Google Identity Services, loaded only on pages that show the Google button. */

// The OAuth web client of the website (public). Another build can name its own.
const FROM_BUILD: unknown = import.meta.env.VITE_GOOGLE_CLIENT_ID;
const WEBSITE_CLIENT = "861903529926-rsusvsf0s1jg8oatu7oamedb5c8e2f45.apps.googleusercontent.com";
/** Empty turns the button off; unset uses the website's own client. */
export const GOOGLE_CLIENT_ID: string =
  typeof FROM_BUILD === "string" ? FROM_BUILD : WEBSITE_CLIENT;

const SCRIPT = "https://accounts.google.com/gsi/client";

export interface CredentialResponse {
  credential?: string;
}

interface GoogleId {
  initialize(options: {
    client_id: string;
    callback: (response: CredentialResponse) => void;
    nonce: string;
    ux_mode?: "popup";
    context?: "signin" | "signup" | "use";
    use_fedcm_for_button?: boolean;
  }): void;
  renderButton(
    parent: HTMLElement,
    options: {
      theme?: "outline" | "filled_blue";
      size?: "large" | "medium";
      text?: "continue_with" | "signin_with" | "signup_with";
      shape?: "rectangular" | "pill";
      width?: number;
      logo_alignment?: "left" | "center";
    },
  ): void;
}

declare global {
  interface Window {
    google?: { accounts: { id: GoogleId } };
  }
}

let loading: Promise<GoogleId> | null = null;

export function loadGoogle(): Promise<GoogleId> {
  if (window.google?.accounts.id) return Promise.resolve(window.google.accounts.id);
  loading ??= new Promise<GoogleId>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = SCRIPT;
    script.async = true;
    script.onload = () => {
      const id = window.google?.accounts.id;
      if (id) resolve(id);
      else reject(new Error("Google's script loaded without accounts.id"));
    };
    script.onerror = () => {
      loading = null; // a later page may try again
      reject(new Error("Google's script did not load"));
    };
    document.head.appendChild(script);
  });
  return loading;
}
