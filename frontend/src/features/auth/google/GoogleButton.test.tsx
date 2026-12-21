import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { GoogleButton } from "./GoogleButton";

const nonce = vi.fn<() => Promise<string | null>>();
vi.mock("@/auth/api", () => ({ googleNonce: () => nonce() }));

const initialize = vi.fn();
const renderButton = vi.fn();
vi.mock("./gis", () => ({
  GOOGLE_CLIENT_ID: "client-id",
  loadGoogle: () => Promise.resolve({ initialize, renderButton }),
}));

describe("GoogleButton", () => {
  beforeEach(() => {
    nonce.mockReset();
    initialize.mockReset();
    renderButton.mockReset();
  });

  it("hides itself when Google sign-in is off on the API", async () => {
    nonce.mockResolvedValue(null);
    const gone = vi.fn();
    render(<GoogleButton onCredential={vi.fn()} onUnavailable={gone} />);
    await waitFor(() => {
      expect(gone).toHaveBeenCalled();
    });
    expect(screen.queryByTestId("google-button")).toBeNull();
  });

  it("hands Google's credential on, with the API's nonce", async () => {
    nonce.mockResolvedValue("n-1");
    const got = vi.fn();
    render(<GoogleButton onCredential={got} />);
    await waitFor(() => {
      expect(renderButton).toHaveBeenCalled();
    });
    const options = initialize.mock.calls[0]?.[0] as {
      nonce: string;
      client_id: string;
      callback: (r: { credential?: string }) => void;
    };
    expect(options.nonce).toBe("n-1");
    expect(options.client_id).toBe("client-id");
    options.callback({ credential: "id-token" });
    expect(got).toHaveBeenCalledWith("id-token");
  });
});
