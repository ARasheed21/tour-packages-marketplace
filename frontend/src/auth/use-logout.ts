import { useNavigate } from "react-router";

import { logout } from "./api";

export function useLogout(): () => Promise<void> {
  const navigate = useNavigate();
  return async () => {
    // Leave first: a protected page would otherwise send the signed-out person to log in, and
    // remember itself for whoever logs in next.
    await navigate("/", { replace: true });
    // A page with unsaved changes asks first, and then nothing has moved yet.
    if (window.location.pathname !== "/") return;
    await logout().catch(() => undefined);
  };
}
