/**
 * Minimal HTTP client for the command centre API.
 *
 * - The browser sends the HttpOnly session cookie automatically (same origin).
 * - Every change (non-GET request) carries the CSRF token in X-ACCC-CSRF.
 * - Errors become ApiError with the server's code, message and any problem list.
 * - A 401 tells the app that the session ended, so it can show the sign-in page.
 */

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly problems: string[];

  constructor(status: number, code: string, message: string, problems: string[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.problems = problems;
  }
}

let csrfToken: string | null = null;

export function setCsrfToken(token: string | null): void {
  csrfToken = token;
}

type Listener = () => void;
const signedOutListeners = new Set<Listener>();

/** Called whenever the API answers 401 (session expired or missing). */
export function onSignedOut(listener: Listener): () => void {
  signedOutListeners.add(listener);
  return () => {
    signedOutListeners.delete(listener);
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function itemText(item: unknown): string {
  if (isRecord(item) && typeof item.message === "string") return item.message;
  return String(item);
}

/** Turn an error response body into an ApiError (handles every shape the API uses). */
export function errorFromBody(status: number, body: unknown): ApiError {
  const detail = isRecord(body) ? body.detail : body;
  if (isRecord(detail)) {
    const code = typeof detail.code === "string" ? detail.code : `http_${status}`;
    const message = typeof detail.message === "string" ? detail.message : `HTTP ${status}`;
    const extra = detail.problems ?? detail.reasons;
    const problems = Array.isArray(extra) ? extra.map(itemText) : [];
    return new ApiError(status, code, message, problems);
  }
  if (Array.isArray(detail)) {
    // FastAPI request validation errors: [{loc: [...], msg: "..."}]
    const problems = detail.map((item) => {
      if (!isRecord(item)) return String(item);
      const location = Array.isArray(item.loc)
        ? item.loc.filter((part) => part !== "body").join(".")
        : "";
      return location ? `${location}: ${String(item.msg)}` : String(item.msg);
    });
    return new ApiError(status, "invalid_request", "The request was not accepted.", problems);
  }
  // Plain-text bodies are shown as they are, unless they are an HTML error page or very long.
  const usable = typeof detail === "string" && detail && !detail.trimStart().startsWith("<") && detail.length <= 300;
  return new ApiError(status, `http_${status}`, usable ? detail : `HTTP ${status}`);
}

export type QueryValue = string | number | boolean | null | undefined | readonly string[];

/** Build "?a=1&status=x&status=y", skipping empty values. */
export function query(params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) search.append(key, item);
    } else {
      search.append(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

export interface RequestOptions {
  signal?: AbortSignal;
  /** Set false for calls where a 401 is expected (sign-in checks). */
  notifySignedOut?: boolean;
}

export async function request<T>(
  method: "GET" | "POST" | "PATCH" | "PUT" | "DELETE",
  path: string,
  body?: unknown,
  options: RequestOptions = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrfToken) headers["X-ACCC-CSRF"] = csrfToken;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      0,
      "network",
      "Cannot reach the command centre. Is `uv run accc serve` still running?",
    );
  }
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  let payload: unknown = undefined;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    if (response.status === 401 && options.notifySignedOut !== false) {
      for (const listener of signedOutListeners) listener();
    }
    throw errorFromBody(response.status, payload);
  }
  return payload as T;
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/** The SHA-256 of a file, as lower-case hex (the server checks every upload against it). */
export async function sha256Hex(file: Blob): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Upload a file as the raw request body (no multipart), with its checksum. */
export async function upload<T>(path: string, file: File, mediaType: string): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "Content-Type": mediaType,
    "X-ACCC-SHA256": await sha256Hex(file),
  };
  if (csrfToken) headers["X-ACCC-CSRF"] = csrfToken;
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method: "PUT",
      headers,
      body: file,
      credentials: "same-origin",
    });
  } catch {
    throw new ApiError(0, "network", "Cannot reach the command centre. Is `uv run accc serve` still running?");
  }
  const text = await response.text();
  let payload: unknown = undefined;
  try {
    payload = text ? JSON.parse(text) : undefined;
  } catch {
    payload = text;
  }
  if (!response.ok) throw errorFromBody(response.status, payload);
  return payload as T;
}
