/** The dashboard's pages and their URLs (pure functions, no React). */

export type Route =
  | { page: "overview" }
  | { page: "studio" }
  | { page: "approvals" }
  | { page: "jobs" }
  | { page: "job"; id: string }
  | { page: "projects" }
  | { page: "project"; id: string }
  | { page: "channels" }
  | { page: "providers" }
  | { page: "videos" }
  | { page: "library" }
  | { page: "characters" }
  | { page: "audit" }
  | { page: "not_found"; path: string };

const FIXED: Record<string, Route> = {
  "/": { page: "overview" },
  "/studio": { page: "studio" },
  "/approvals": { page: "approvals" },
  "/jobs": { page: "jobs" },
  "/projects": { page: "projects" },
  "/channels": { page: "channels" },
  "/providers": { page: "providers" },
  "/videos": { page: "videos" },
  "/library": { page: "library" },
  "/characters": { page: "characters" },
  "/audit": { page: "audit" },
};

const DETAIL = /^\/(jobs|projects)\/([A-Za-z0-9_-]{1,64})$/;

export function parseRoute(pathname: string): Route {
  const path = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  const fixed = FIXED[path || "/"];
  if (fixed) return fixed;
  const match = DETAIL.exec(path);
  if (match?.[2]) {
    return match[1] === "jobs" ? { page: "job", id: match[2] } : { page: "project", id: match[2] };
  }
  return { page: "not_found", path };
}

export function jobPath(id: string): string {
  return `/jobs/${id}`;
}

export function projectPath(id: string): string {
  return `/projects/${id}`;
}
