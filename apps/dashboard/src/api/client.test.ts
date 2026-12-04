import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, errorFromBody, isAbort, onSignedOut, query, request, setCsrfToken } from "./client";

type Call = { url: string; init: RequestInit };

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

/** Replace fetch with a fake that records calls and answers with `answer`. */
function fakeFetch(answer: () => Response | Promise<Response>): Call[] {
  const calls: Call[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return answer();
  });
  return calls;
}

function header(call: Call | undefined, name: string): string | undefined {
  return (call?.init.headers as Record<string, string> | undefined)?.[name];
}

afterEach(() => {
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

describe("query", () => {
  it("skips empty values and repeats lists", () => {
    expect(query({})).toBe("");
    expect(query({ a: undefined, b: null, c: "" })).toBe("");
    expect(query({ status: ["queued", "running"], limit: 5, archived: false })).toBe(
      "?status=queued&status=running&limit=5&archived=false",
    );
    expect(query({ q: "a b&c" })).toBe("?q=a+b%26c");
  });
});

describe("errorFromBody", () => {
  it("reads the API's own error shape", () => {
    const error = errorFromBody(422, {
      detail: { code: "policy_denied", message: "Refused", reasons: [{ code: "provider_paid", message: "Paid" }] },
    });
    expect(error).toBeInstanceOf(ApiError);
    expect([error.status, error.code, error.message, error.problems]).toEqual([422, "policy_denied", "Refused", ["Paid"]]);
    expect(errorFromBody(422, { detail: { code: "x", message: "y", problems: ["a", "b"] } }).problems).toEqual(["a", "b"]);
  });

  it("reads FastAPI validation errors", () => {
    const error = errorFromBody(422, {
      detail: [{ loc: ["body", "name"], msg: "Field required" }, { loc: [], msg: "Bad" }],
    });
    expect(error.code).toBe("invalid_request");
    expect(error.problems).toEqual(["name: Field required", "Bad"]);
  });

  it("falls back to the status for other bodies", () => {
    expect(errorFromBody(500, undefined).message).toBe("HTTP 500");
    expect(errorFromBody(400, "Invalid host header").message).toBe("Invalid host header");
    expect(errorFromBody(502, "<html><body>Bad gateway</body></html>").message).toBe("HTTP 502");
    expect(errorFromBody(500, "x".repeat(301)).message).toBe("HTTP 500");
  });
});

describe("request", () => {
  it("sends the CSRF token with changes, never with reads", async () => {
    const calls = fakeFetch(() => json(200, { ok: true }));
    setCsrfToken("csrf-123");
    await request("GET", "/jobs");
    await request("POST", "/jobs", { title: "x" });
    expect(calls.map((c) => c.url)).toEqual(["/api/jobs", "/api/jobs"]);
    expect(header(calls[0], "X-ACCC-CSRF")).toBeUndefined();
    expect(header(calls[1], "X-ACCC-CSRF")).toBe("csrf-123");
    expect(header(calls[1], "Content-Type")).toBe("application/json");
    expect(calls[1]?.init.body).toBe('{"title":"x"}');
    expect(calls[1]?.init.credentials).toBe("same-origin");
  });

  it("returns parsed JSON, or nothing for 204", async () => {
    fakeFetch(() => json(200, [{ id: "a" }]));
    expect(await request("GET", "/jobs")).toEqual([{ id: "a" }]);
    fakeFetch(() => new Response(null, { status: 204 }));
    expect(await request("POST", "/auth/logout")).toBeUndefined();
  });

  it("reports an ended session to listeners unless told not to", async () => {
    const listener = vi.fn();
    const stop = onSignedOut(listener);
    fakeFetch(() => json(401, { detail: { code: "session_expired", message: "Sign in again" } }));
    await expect(request("GET", "/jobs")).rejects.toMatchObject({ status: 401, code: "session_expired" });
    expect(listener).toHaveBeenCalledTimes(1);
    await expect(request("GET", "/auth/me", undefined, { notifySignedOut: false })).rejects.toBeInstanceOf(ApiError);
    expect(listener).toHaveBeenCalledTimes(1);
    stop();
    await expect(request("GET", "/jobs")).rejects.toBeInstanceOf(ApiError);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("explains network failures and passes aborts through", async () => {
    fakeFetch(() => Promise.reject(new TypeError("fetch failed")));
    await expect(request("GET", "/jobs")).rejects.toMatchObject({ status: 0, code: "network" });
    fakeFetch(() => Promise.reject(new DOMException("aborted", "AbortError")));
    const error = await request("GET", "/jobs").catch((caught: unknown) => caught);
    expect(isAbort(error)).toBe(true);
  });
});
