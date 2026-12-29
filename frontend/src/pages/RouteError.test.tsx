import { render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { reportCrash } from "@/lib/crash-reports";
import { reload } from "@/lib/new-version";

import { RouteError } from "./RouteError";

vi.mock("@/lib/new-version", async (original) => ({
  ...(await original<typeof import("@/lib/new-version")>()),
  reload: vi.fn(),
}));

const MISSING = "Failed to fetch dynamically imported module: https://x/assets/TourPage-a1.js";

function open(error: Error) {
  const router = createMemoryRouter(
    [{ path: "/", lazy: () => Promise.reject(error), errorElement: <RouteError /> }],
    { initialEntries: ["/"] },
  );
  return render(<RouterProvider router={router} />);
}

vi.mock("@/lib/crash-reports", () => ({ reportCrash: vi.fn() }));

beforeEach(() => {
  vi.mocked(reportCrash).mockClear();
  vi.mocked(reload).mockClear();
  sessionStorage.clear();
  vi.spyOn(console, "error").mockImplementation(() => undefined);
});

describe("A page that breaks", () => {
  it.each([
    MISSING,
    "error loading dynamically imported module: https://x/assets/a.js",
    "Importing a module script failed.",
    "'text/html' is not a valid JavaScript MIME type.",
    "Unable to preload CSS for /assets/a.css",
  ])("is loaded again by itself when its code is gone: %s", async (message) => {
    open(new TypeError(message));
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(reportCrash).not.toHaveBeenCalled();
    expect(screen.getByRole("status")).toHaveTextContent("Loading the newest version");
  });

  it("asks the person when that did not help", async () => {
    const first = open(new TypeError(MISSING));
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1));
    first.unmount();
    open(new TypeError(MISSING));
    expect(await screen.findByRole("alert")).toHaveTextContent("This page didn't load");
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("asks the person when it broke for another reason", async () => {
    const error = new Error("Cannot read properties of undefined");
    open(error);
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(reportCrash).toHaveBeenCalledExactlyOnceWith("page", error);
    expect(reload).not.toHaveBeenCalled();
  });

  it("asks the person when there is no connection, or nowhere to note the reload", async () => {
    const online = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const first = open(new TypeError(MISSING));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    first.unmount();
    online.mockRestore();
    const storage = vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("no", "SecurityError");
    });
    open(new TypeError(MISSING));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    storage.mockRestore();
    expect(reload).not.toHaveBeenCalled();
  });

  it("asks the person when the storage is full", async () => {
    const storage = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    open(new TypeError(MISSING));
    expect(await screen.findByRole("alert")).toBeInTheDocument();
    storage.mockRestore();
    expect(reload).not.toHaveBeenCalled();
  });
});
