/** YouTube helpers: sign-in outcomes, tag and description limits, upload progress. */

import type { UploadOut } from "../api/types.gen";

export const TITLE_MAX = 100;
export const DESCRIPTION_MAX_BYTES = 5000;
export const TAGS_MAX = 500;
const FINAL_STATES = ["processed", "failed", "rejected", "deleted"];

export interface Message {
  tone: "success" | "warning";
  text: string;
}

/** What the Channels page says after Google sends the browser back (`?youtube=...`). */
export function signInMessage(outcome: string | null): Message | null {
  switch (outcome) {
    case null:
    case "":
      return null;
    case "connected":
      return {
        tone: "success",
        text: "YouTube is connected. Uploads from this channel go to the YouTube channel shown below, always as private videos.",
      };
    case "denied":
      return { tone: "warning", text: "Access was not allowed on Google's page, so nothing was connected." };
    case "expired":
      return { tone: "warning", text: "That sign-in had expired or was already used. Press Connect YouTube again." };
    case "no_channel":
      return {
        tone: "warning",
        text: "That Google account has no YouTube channel yet. Create the channel on YouTube, then connect again.",
      };
    case "no_credential_store":
      return {
        tone: "warning",
        text: "This computer has no credential store to keep the sign-in in (on Windows: Windows Credential Manager), so nothing was kept.",
      };
    default:
      return {
        tone: "warning",
        text: "The sign-in did not complete. Try again; the command centre's log says what Google answered.",
      };
  }
}

/** Tags typed as "fox, snow fox, Fox" become ["fox", "snow fox"]: trimmed, no repeats. */
export function parseTags(text: string): string[] {
  const seen = new Set<string>();
  const tags: string[] = [];
  for (const part of text.split(",")) {
    const tag = part.trim();
    if (tag && !seen.has(tag.toLowerCase())) {
      seen.add(tag.toLowerCase());
      tags.push(tag);
    }
  }
  return tags;
}

/** Tag length as YouTube counts it: quotes around a tag with a space, plus the commas. */
export function tagsLength(tags: string[]): number {
  const total = tags.reduce((sum, tag) => sum + tag.length + (tag.includes(" ") ? 2 : 0), 0);
  return total + Math.max(0, tags.length - 1);
}

/** A description's size as YouTube counts it: UTF-8 bytes. */
export function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

/** Problems YouTube would refuse, shown before the form is sent. */
export function metadataProblems(title: string, description: string, tags: string[]): string[] {
  const problems: string[] = [];
  if (!title.trim()) problems.push("The title is empty.");
  if (title.length > TITLE_MAX) problems.push(`The title has ${title.length} characters; YouTube allows ${TITLE_MAX}.`);
  if (/[<>]/.test(title) || /[<>]/.test(description)) problems.push("YouTube does not accept < or > in titles and descriptions.");
  if (byteLength(description) > DESCRIPTION_MAX_BYTES) problems.push("The description is longer than YouTube allows.");
  if (tags.some((tag) => /[<>]/.test(tag))) problems.push("Tags may not contain < or >.");
  if (tagsLength(tags) > TAGS_MAX) problems.push(`The tags add up to ${tagsLength(tags)} characters; YouTube allows ${TAGS_MAX}.`);
  return problems;
}

export function uploadProgress(upload: UploadOut): number {
  return upload.size_bytes > 0 ? Math.min(1, upload.bytes_sent / upload.size_bytes) : 0;
}

export function processingDone(upload: UploadOut): boolean {
  return FINAL_STATES.includes(upload.youtube_state.uploadStatus ?? "");
}

/** While true, the page keeps refreshing the upload. */
export function uploadBusy(upload: UploadOut): boolean {
  if (upload.status === "queued" || upload.status === "uploading") return true;
  return upload.status === "uploaded" && !processingDone(upload);
}

/** One line about where YouTube is with an uploaded video. */
export function youtubeStateText(upload: UploadOut): string {
  const state = upload.youtube_state;
  switch (state.uploadStatus) {
    case "processed":
      return "Ready on YouTube (private).";
    case "uploaded":
      return "Uploaded (private). YouTube is processing it.";
    case "rejected":
      return `YouTube rejected it: ${state.rejectionReason ?? "no reason given"}.`;
    case "failed":
      return `YouTube could not process it: ${state.failureReason ?? "no reason given"}.`;
    case "deleted":
      return "It is no longer on YouTube (deleted).";
    default:
      return "On YouTube (private).";
  }
}

/** Uploads that block preparing another one for the same video. */
export function activeUpload(uploads: UploadOut[], assetId: string): UploadOut | undefined {
  return uploads.find(
    (u) => u.asset_id === assetId && ["awaiting_approval", "queued", "uploading", "uploaded"].includes(u.status),
  );
}
