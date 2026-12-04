/** Putting lists of files in a useful order. */

import type { AssetOut } from "../api/types.gen";

type Ordered = Pick<AssetOut, "id" | "job_id" | "filename" | "created_at">;

const names = new Intl.Collator("en", { numeric: true });

/**
 * Newest job first, and each job's files in name order (scene_01, scene_02...).
 *
 * Newest first on its own would show a job's scenes backwards, and a list of files invites
 * picking from the top. A job's files are stored in one import, often within the same
 * millisecond, so their times cannot order them; their names can, because a worker numbers
 * a series. Numbers in names compare as numbers (scene_2 before scene_10). Jobs are ordered
 * by the time of their first file.
 */
export function byJob<T extends Ordered>(assets: readonly T[]): T[] {
  const time = (asset: T) => Date.parse(asset.created_at);
  const group = (asset: T) => asset.job_id ?? asset.id;
  const started = new Map<string, number>();
  for (const asset of assets) {
    const first = started.get(group(asset));
    if (first === undefined || time(asset) < first) started.set(group(asset), time(asset));
  }
  const start = (asset: T) => started.get(group(asset)) ?? time(asset);
  return [...assets].sort(
    (a, b) =>
      start(b) - start(a) ||
      group(a).localeCompare(group(b)) ||
      names.compare(a.filename, b.filename) ||
      a.id.localeCompare(b.id),
  );
}
