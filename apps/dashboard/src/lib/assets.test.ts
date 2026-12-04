import { describe, expect, it } from "vitest";
import { byJob } from "./assets";

const file = (id: string, job_id: string | null, created_at: string, filename = `${id}.png`) => ({
  id,
  job_id,
  filename,
  created_at,
});

describe("byJob", () => {
  it("shows the newest job first, with each job's files in name order", () => {
    // One import stores a job's files within the same moment, and ids are random within it.
    const at = "2026-12-02T10:00:00Z";
    const files = [
      file("narration", "job_a", "2026-12-01T10:00:00Z"),
      file("ast_a", "job_b", at, "scene_03.png"),
      file("ast_c", "job_b", at, "scene_01.png"),
      file("ast_b", "job_b", at, "scene_02.png"),
    ];
    expect(byJob(files).map((f) => f.filename)).toEqual([
      "scene_01.png",
      "scene_02.png",
      "scene_03.png",
      "narration.png",
    ]);
  });

  it("compares numbers in names as numbers", () => {
    const at = "2026-12-02T10:00:00Z";
    const files = [file("b", "job_a", at, "scene_10.png"), file("a", "job_a", at, "scene_2.png")];
    expect(byJob(files).map((f) => f.filename)).toEqual(["scene_2.png", "scene_10.png"]);
  });

  it("compares times as times, not text", () => {
    // As text, "...:00Z" sorts after "...:00.5Z", which would put these two jobs the wrong way round.
    const files = [file("older", "job_b", "2026-12-02T10:00:00Z"), file("newer", "job_a", "2026-12-02T10:00:00.5Z")];
    expect(byJob(files).map((f) => f.id)).toEqual(["newer", "older"]);
  });

  it("treats a file without a job as a group of its own", () => {
    const files = [file("scene", "job_a", "2026-12-02T10:00:00Z"), file("loose", null, "2026-12-03T10:00:00Z")];
    expect(byJob(files).map((f) => f.id)).toEqual(["loose", "scene"]);
  });

  it("does not change the list it was given", () => {
    const files = [file("b", "job_a", "2026-12-02T10:00:00Z"), file("a", "job_a", "2026-12-02T10:00:00Z")];
    byJob(files);
    expect(files.map((f) => f.id)).toEqual(["b", "a"]);
  });
});
