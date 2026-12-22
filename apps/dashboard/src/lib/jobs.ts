/** What a job's page says about its run: the notes on Kaggle, and what was measured. */

import type { JobOut } from "../api/types.gen";
import { asText, sentence } from "./format";

const STOP_IT_THERE = "open View Active Events on kaggle.com and stop it there";

/** A run on Kaggle does not end when its job is cancelled here, and it uses the free GPU hours. */
export function kaggleNote(job: Pick<JobOut, "provider_id" | "status" | "started_at">): string | null {
  if (!job.provider_id.startsWith("kaggle")) return null;
  if (job.status === "running") {
    return `Cancelling ends the job here, but its run on Kaggle goes on and uses your free GPU hours. To save them, ${STOP_IT_THERE} too.`;
  }
  if (job.status === "cancelled" && job.started_at) {
    return `This job's run may still be running on Kaggle and using your free GPU hours. To save them, ${STOP_IT_THERE}.`;
  }
  return null;
}

/** "free_gpu_hours_left": 27.9 -> ["Free GPU hours left", "27.9"]; what was not measured is left out. */
export function measurements(metrics: Record<string, unknown>): [string, string][] {
  return Object.entries(metrics)
    .map(([key, value]): [string, string] => [
      sentence(key).replace(/\bgpu\b/i, "GPU").replace(/\bgb\b/, "GB").replace(/\bkaggle\b/i, "Kaggle"),
      Array.isArray(value) ? value.map(asText).join(", ") : asText(value),
    ])
    .filter(([, value]) => value !== "");
}
