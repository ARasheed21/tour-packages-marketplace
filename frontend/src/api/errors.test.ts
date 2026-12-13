import { ApiError, errorMessage, toApiError } from "./errors";

function response(status: number, headers: Record<string, string> = {}) {
  return new Response(null, { status, headers });
}

describe("toApiError", () => {
  it("reads the API's error envelope", () => {
    const error = toApiError(
      {
        error: {
          code: "INSUFFICIENT_CAPACITY",
          message: "m",
          details: { left: 2 },
          request_id: "r1",
        },
      },
      response(409),
    );
    expect(error).toMatchObject({ code: "INSUFFICIENT_CAPACITY", status: 409, requestId: "r1" });
    expect(error.details).toEqual({ left: 2 });
  });

  it("copes with an answer that is not from the API, such as a proxy page", () => {
    const error = toApiError("<html>Bad gateway</html>", response(502, { "X-Request-ID": "r2" }));
    expect(error).toMatchObject({ code: "UNEXPECTED_RESPONSE", status: 502, requestId: "r2" });
  });

  it("keeps Retry-After for rate limits", () => {
    const error = toApiError(
      { error: { code: "RATE_LIMITED", message: "m" } },
      response(429, { "Retry-After": "30" }),
    );
    expect(errorMessage(error)).toBe("Too many attempts. Try again in 30 seconds.");
  });
});

describe("errorMessage", () => {
  it("uses a friendly message for known codes", () => {
    const error = new ApiError({ code: "INVALID_CREDENTIALS", message: "raw", status: 401 });
    expect(errorMessage(error)).toBe("The email or password is wrong.");
  });

  it("says the server can't be reached when a gateway answers instead of the API", () => {
    const error = toApiError("Bad Gateway", response(502));
    expect(errorMessage(error)).toMatch(/couldn't reach the server/);
  });

  it("shows the request ID for server failures, so they can be found in the logs", () => {
    const error = new ApiError({
      code: "INTERNAL_ERROR",
      message: "raw",
      status: 500,
      requestId: "abc",
    });
    expect(errorMessage(error)).toContain("abc");
  });

  it("lists field problems of a validation error", () => {
    const error = new ApiError({
      code: "VALIDATION_ERROR",
      message: "raw",
      status: 422,
      details: [{ field: "email", reason: "bad" }, "noise"],
    });
    expect(error.fieldProblems).toEqual([{ field: "email", reason: "bad" }]);
  });
});
