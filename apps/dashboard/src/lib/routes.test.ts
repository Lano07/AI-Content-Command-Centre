import { describe, expect, it } from "vitest";
import { jobPath, parseRoute, projectPath } from "./routes";

describe("parseRoute", () => {
  it("knows the fixed pages, with or without a trailing slash", () => {
    expect(parseRoute("/")).toEqual({ page: "overview" });
    expect(parseRoute("")).toEqual({ page: "overview" });
    expect(parseRoute("/approvals")).toEqual({ page: "approvals" });
    expect(parseRoute("/jobs/")).toEqual({ page: "jobs" });
    expect(parseRoute("/audit//")).toEqual({ page: "audit" });
    expect(parseRoute("/videos")).toEqual({ page: "videos" });
    expect(parseRoute("/studio")).toEqual({ page: "studio" });
    expect(parseRoute("/library/")).toEqual({ page: "library" });
    expect(parseRoute("/characters")).toEqual({ page: "characters" });
  });

  it("reads job and project IDs", () => {
    expect(parseRoute("/jobs/job_01JF3Z")).toEqual({ page: "job", id: "job_01JF3Z" });
    expect(parseRoute("/projects/prj_42/")).toEqual({ page: "project", id: "prj_42" });
  });

  it("refuses anything else", () => {
    expect(parseRoute("/jobs/a/b")).toEqual({ page: "not_found", path: "/jobs/a/b" });
    expect(parseRoute("/jobs/has space")).toEqual({ page: "not_found", path: "/jobs/has space" });
    expect(parseRoute(`/jobs/${"x".repeat(65)}`).page).toBe("not_found");
    expect(parseRoute("/settings")).toEqual({ page: "not_found", path: "/settings" });
  });

  it("builds the paths it parses", () => {
    expect(parseRoute(jobPath("job_1"))).toEqual({ page: "job", id: "job_1" });
    expect(parseRoute(projectPath("prj_1"))).toEqual({ page: "project", id: "prj_1" });
  });
});
