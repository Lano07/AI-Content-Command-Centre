import { describe, expect, it } from "vitest";
import type { ScriptOut, SourceOut } from "../api/types.gen";
import { musicType } from "../pages/LibraryPage";
import { videoOf } from "../pages/ApprovalsPage";
import { claimsWithSources, newest } from "./Pipeline";

describe("pipeline helpers", () => {
  it("finds the newest version, or the newest with a status", () => {
    const versions = [
      { version: 1, status: "approved" },
      { version: 3, status: "pending_approval" },
      { version: 2, status: "approved" },
    ];
    expect(newest(versions)?.version).toBe(3);
    expect(newest(versions, "approved")?.version).toBe(2);
    expect(newest(versions, "rejected")).toBeUndefined();
  });

  it("links a script's facts to the project's sources and skips unknown ones", () => {
    const script = { claims: [{ text: "Foxes hear mice", source_ids: ["src_a", "src_gone"] }] } as ScriptOut;
    const sources = [{ id: "src_a", title: "Fox study", url: "https://example.org/fox" }] as SourceOut[];
    expect(claimsWithSources(script, sources)).toEqual([
      { text: "Foxes hear mice", sources: [{ id: "src_a", title: "Fox study", url: "https://example.org/fox" }] },
    ]);
  });

  it("recognises music files by type or by name", () => {
    const file = (name: string, type: string) => new File(["x"], name, { type });
    expect(musicType(file("song.mp3", ""))).toBe("audio/mpeg");
    expect(musicType(file("song.bin", "audio/mpeg"))).toBe("audio/mpeg");
    expect(musicType(file("take.WAV", ""))).toBe("audio/wav");
    expect(musicType(file("take", "audio/x-wav"))).toBe("audio/wav");
    expect(musicType(file("song.flac", "audio/flac"))).toBeNull();
  });

  it("finds the finished video among a job's results (it needs the checklist)", () => {
    const asset = (role: string, media_type: string) => ({ id: role, filename: role, media_type, size_bytes: 1, role });
    expect(videoOf([asset("report", "application/json"), asset("video", "video/mp4")])?.id).toBe("video");
    expect(videoOf([asset("image", "image/png")])).toBeUndefined();
    // Scene clips are ingredients: they are watched, not checked against the list.
    expect(videoOf([asset("clips", "video/mp4")])).toBeUndefined();
  });
});

describe("channel profile editor", () => {
  it("accepts a JSON object and explains anything else", async () => {
    const { parseProfile } = await import("../pages/ChannelsPage");
    expect(parseProfile('{"voice": "af_heart"}').profile).toEqual({ voice: "af_heart" });
    expect(parseProfile("").profile).toEqual({});
    expect(parseProfile("[1, 2]").problem).toMatch(/JSON object/);
    expect(parseProfile("{voice: x}").problem).toMatch(/Not valid JSON/);
  });
});
