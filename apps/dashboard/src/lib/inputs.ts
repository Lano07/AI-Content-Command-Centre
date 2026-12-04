/**
 * Choosing a job's input files (for example the scene images and narration of a video).
 *
 * Only approved files of the project can be inputs; the server checks this again.
 */

import type { AssetOut, InputRuleOut, JobInputIn } from "../api/types.gen";
import { byJob } from "./assets";

/** Selected asset ids per input role, in the order the user picked them. */
export type InputSelection = Record<string, string[]>;

/** "narration" -> "Narration". */
export function roleLabel(role: string): string {
  const words = role.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Approved files of the project that a rule accepts: newest job first, each job's files in name order. */
export function candidates(rule: InputRuleOut, assets: readonly AssetOut[]): AssetOut[] {
  return byJob(assets.filter((a) => a.status === "approved" && rule.media_types.includes(a.media_type)));
}

/** A starting point: the newest job's file for single-file roles, nothing for lists. */
export function initialSelection(rules: readonly InputRuleOut[], assets: readonly AssetOut[]): InputSelection {
  const selection: InputSelection = {};
  for (const rule of rules) {
    const newest = candidates(rule, assets)[0];
    selection[rule.role] = rule.max_count === 1 && newest ? [newest.id] : [];
  }
  return selection;
}

/** Click to add a file at the end; click again to take it out (the others keep their order). */
export function toggle(selected: readonly string[], id: string, max: number): string[] {
  if (selected.includes(id)) return selected.filter((x) => x !== id);
  if (selected.length >= max) return [...selected];
  return [...selected, id];
}

/** "1 to 30 files", "up to 1 file"... */
export function countText(rule: InputRuleOut): string {
  if (rule.min_count === rule.max_count) return `${rule.min_count} file${rule.min_count === 1 ? "" : "s"}`;
  if (rule.min_count === 0) return `up to ${rule.max_count} file${rule.max_count === 1 ? "" : "s"}`;
  return `${rule.min_count} to ${rule.max_count} files`;
}

/** The request body's inputs, plus problems to show before sending. */
export function buildInputs(
  rules: readonly InputRuleOut[],
  selection: InputSelection,
): { inputs: JobInputIn[]; problems: string[] } {
  const inputs: JobInputIn[] = [];
  const problems: string[] = [];
  for (const rule of rules) {
    const chosen = selection[rule.role] ?? [];
    if (chosen.length < rule.min_count || chosen.length > rule.max_count) {
      problems.push(`${roleLabel(rule.role)}: choose ${countText(rule)}.`);
    }
    for (const id of chosen) inputs.push({ role: rule.role, asset_id: id });
  }
  return { inputs, problems };
}

