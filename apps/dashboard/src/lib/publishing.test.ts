import { describe, expect, it } from "vitest";
import type { UploadOut } from "../api/types.gen";
import {
  activeUpload,
  byteLength,
  metadataProblems,
  parseTags,
  signInMessage,
  tagsLength,
  uploadBusy,
  uploadProgress,
  youtubeStateText,
} from "./publishing";

function upload(changes: Partial<UploadOut> = {}): UploadOut {
  return {
    id: "upl_1",
    project_id: "prj_1",
    channel_id: "chn_1",
    asset_id: "ast_1",
    status: "uploaded",
    title: "Three hearts",
    description: "",
    tags: [],
    category_id: 27,
    language: "en",
    made_for_kids: false,
    synthetic_media: true,
    privacy: "private",
    youtube_channel_id: "UC1",
    youtube_title: "Ocean Facts",
    approval_id: "apr_1",
    size_bytes: 1000,
    bytes_sent: 250,
    attempts: 1,
    next_attempt_at: null,
    started_at: null,
    finished_at: null,
    youtube_video_id: "vid1",
    youtube_state: {},
    checked_at: null,
    error_code: null,
    error_message: null,
    created_by: "agent",
    created_at: "2026-12-05T10:00:00Z",
    updated_at: "2026-12-05T10:00:00Z",
    studio_url: "https://studio.youtube.com/video/vid1/edit",
    ...changes,
  };
}

describe("sign-in outcomes", () => {
  it("explains each outcome in plain words", () => {
    expect(signInMessage(null)).toBeNull();
    expect(signInMessage("connected")?.tone).toBe("success");
    expect(signInMessage("denied")?.text).toContain("not allowed");
    expect(signInMessage("expired")?.text).toContain("Connect YouTube again");
    expect(signInMessage("no_channel")?.text).toContain("no YouTube channel");
    expect(signInMessage("anything else")?.tone).toBe("warning");
  });
});

describe("metadata", () => {
  it("parses tags without repeats", () => {
    expect(parseTags(" fox, snow fox,, Fox ,winter ")).toEqual(["fox", "snow fox", "winter"]);
    expect(parseTags("")).toEqual([]);
  });

  it("counts like YouTube", () => {
    expect(tagsLength(["fox", "red fox"])).toBe(3 + 1 + 9);
    expect(byteLength("é")).toBe(2);
  });

  it("names what YouTube would refuse", () => {
    expect(metadataProblems("A title", "Fine.", ["fox"])).toEqual([]);
    expect(metadataProblems(" ", "", [])).toContain("The title is empty.");
    expect(metadataProblems("t".repeat(101), "", [])[0]).toContain("101 characters");
    expect(metadataProblems("Best <ever>", "", []).join(" ")).toContain("< or >");
    expect(metadataProblems("t", "é".repeat(2600), []).join(" ")).toContain("description");
    expect(metadataProblems("t", "", Array.from({ length: 100 }, (_, i) => `tag${i}`)).join(" ")).toContain("500");
  });
});

describe("upload state", () => {
  it("shows progress and keeps refreshing while YouTube works", () => {
    expect(uploadProgress(upload())).toBe(0.25);
    expect(uploadProgress(upload({ size_bytes: 0 }))).toBe(0);
    expect(uploadBusy(upload({ status: "queued" }))).toBe(true);
    expect(uploadBusy(upload({ youtube_state: { uploadStatus: "uploaded" } }))).toBe(true);
    expect(uploadBusy(upload({ youtube_state: { uploadStatus: "processed" } }))).toBe(false);
    expect(uploadBusy(upload({ status: "failed" }))).toBe(false);
  });

  it("describes where YouTube is", () => {
    expect(youtubeStateText(upload({ youtube_state: { uploadStatus: "processed" } }))).toContain("Ready");
    expect(youtubeStateText(upload({ youtube_state: { uploadStatus: "uploaded" } }))).toContain("processing");
    expect(
      youtubeStateText(upload({ youtube_state: { uploadStatus: "rejected", rejectionReason: "duplicate" } })),
    ).toContain("duplicate");
  });

  it("finds the upload that blocks another one", () => {
    const list = [upload({ id: "a", status: "rejected" }), upload({ id: "b", status: "queued" })];
    expect(activeUpload(list, "ast_1")?.id).toBe("b");
    expect(activeUpload([upload({ status: "failed" })], "ast_1")).toBeUndefined();
  });
});
