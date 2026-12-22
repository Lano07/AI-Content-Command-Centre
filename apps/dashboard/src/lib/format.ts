/** Display helpers: dates, sizes, labels and colour tones for statuses. */

export type Tone = "neutral" | "info" | "progress" | "success" | "warning" | "danger";

const TONES: Record<string, Tone> = {
  // jobs
  draft: "neutral",
  awaiting_approval: "warning",
  queued: "info",
  waiting_for_provider: "warning",
  claimed: "progress",
  running: "progress",
  uploading_result: "progress",
  completed: "success",
  failed: "danger",
  cancelled: "neutral",
  blocked_by_policy: "danger",
  // approvals and assets
  pending: "warning",
  pending_review: "warning",
  approved: "success",
  rejected: "danger",
  // providers and licences
  free: "success",
  trial: "warning",
  paid: "danger",
  unknown: "danger",
  available: "success",
  planned: "neutral",
  excluded: "danger",
  allowed: "success",
  conditional: "warning",
  non_commercial: "warning",
  // projects
  in_production: "progress",
  in_review: "warning",
  changes_requested: "warning",
  // AI Studio requests, scripts and storyboards (Milestone 4)
  proposed: "warning",
  open: "info",
  in_progress: "progress",
  done: "success",
  declined: "neutral",
  pending_approval: "warning",
  superseded: "neutral",
  // productions
  generating: "progress",
  results_review: "warning",
  results_rejected: "danger",
  ready_to_animate: "info",
  clips_approval: "warning",
  animating: "progress",
  clips_review: "warning",
  clips_failed: "warning",
  ready_to_render: "info",
  render_approval: "warning",
  rendering: "progress",
  render_failed: "danger",
  video_review: "warning",
  video_rejected: "danger",
  blocked: "danger",
  // YouTube (Milestone 6)
  uploading: "progress",
  uploaded: "success",
  connected: "success",
  reconnect_needed: "danger",
  // editorial checklist and library
  pass: "success",
  warn: "warning",
  fail: "danger",
  checked: "success",
  unchecked: "warning",
  active: "success",
  retired: "neutral",
  notice: "info",
  warning: "warning",
  approve: "success",
  fix: "warning",
  reject: "danger",
  info: "info",
  minor: "neutral",
  major: "warning",
  blocker: "danger",
};

export function toneOf(value: string): Tone {
  return TONES[value] ?? "neutral";
}

/** "awaiting_approval" -> "awaiting approval" */
export function label(value: string): string {
  return value.replaceAll("_", " ");
}

/** "run_generation" -> "Run generation" */
export function sentence(value: string): string {
  const text = label(value);
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function formatDateTime(iso: string | null | undefined, locale?: string): string {
  if (!iso) return "-";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "medium" }).format(date);
}

export function timeAgo(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "-";
  const then = new Date(iso).getTime();
  if (Number.isNaN(then)) return iso;
  const seconds = Math.round((now - then) / 1000);
  if (seconds < 0) return "in the future";
  if (seconds < 10) return "just now";
  if (seconds < 60) return `${seconds} s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} days ago`;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`;
}

/** Last characters of an ID, enough to tell rows apart: "job_01JF...E0FA" -> "E0FA". */
export function shortId(id: string, length = 6): string {
  return id.length <= length ? id : id.slice(-length);
}

export function percent(fraction: number): string {
  return `${Math.round(Math.min(1, Math.max(0, fraction)) * 100)}%`;
}

/** Safe readers for the free-form `details` objects in approvals. */
export function asRecord(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

export function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

export function asText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : JSON.stringify(value);
}
