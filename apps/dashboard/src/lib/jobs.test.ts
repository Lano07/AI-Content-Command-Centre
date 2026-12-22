import { describe, expect, it } from "vitest";
import { kaggleNote, measurements } from "./jobs";

describe("a job's page", () => {
  const job = { provider_id: "kaggle-free", status: "running", started_at: "2026-12-22T10:00:00Z" } as const;

  it("says that cancelling does not stop the run on Kaggle", () => {
    expect(kaggleNote(job)).toContain("goes on");
    expect(kaggleNote({ ...job, status: "cancelled" })).toContain("may still be running");
  });

  it("says so only when there can be a run on Kaggle", () => {
    expect(kaggleNote({ ...job, provider_id: "local-cpu" })).toBeNull();
    expect(kaggleNote({ ...job, status: "queued", started_at: null })).toBeNull();
    expect(kaggleNote({ ...job, status: "cancelled", started_at: null })).toBeNull();
    expect(kaggleNote({ ...job, status: "completed" })).toBeNull();
  });

  it("shows measurements in words, without the empty ones", () => {
    expect(
      measurements({ minutes_on_kaggle: 12.4, free_gpu_hours_left: 27.9, peak_gpu_memory_gb: null, without_clip: [] }),
    ).toEqual([
      ["Minutes on Kaggle", "12.4"],
      ["Free GPU hours left", "27.9"],
    ]);
    expect(measurements({ peak_gpu_memory_gb: 14.2, without_clip: [2, 5] })).toEqual([
      ["Peak GPU memory GB", "14.2"],
      ["Without clip", "2, 5"],
    ]);
  });
});
