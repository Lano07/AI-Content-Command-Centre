import { describe, expect, it } from "vitest";
import type { AssetOut, InputRuleOut } from "../api/types.gen";
import { buildInputs, candidates, countText, initialSelection, roleLabel, toggle } from "./inputs";

function asset(
  id: string,
  media_type: string,
  created_at: string,
  status: AssetOut["status"] = "approved",
  job_id = `job_${id}`,
): AssetOut {
  return {
    id,
    project_id: "prj_1",
    job_id,
    kind: "image",
    role: "image",
    status,
    filename: `${id}.bin`,
    media_type,
    size_bytes: 10,
    sha256: "0".repeat(64),
    metadata: {},
    created_at,
    decided_at: null,
    content_url: `/api/assets/${id}/content`,
  };
}

const images: InputRuleOut = { role: "images", media_types: ["image/png"], min_count: 1, max_count: 3 };
const narration: InputRuleOut = { role: "narration", media_types: ["audio/wav"], min_count: 1, max_count: 1 };
const captions: InputRuleOut = { role: "captions", media_types: ["application/x-subrip"], min_count: 0, max_count: 1 };
const assets = [
  asset("old_png", "image/png", "2026-12-01T10:00:00Z"),
  asset("new_png", "image/png", "2026-12-02T10:00:00Z"),
  asset("pending_png", "image/png", "2026-12-03T10:00:00Z", "pending_review"),
  asset("wav", "audio/wav", "2026-12-02T11:00:00Z"),
];

describe("input selection", () => {
  it("offers approved files of the right type, newest first", () => {
    expect(candidates(images, assets).map((a) => a.id)).toEqual(["new_png", "old_png"]);
    expect(candidates(captions, assets)).toEqual([]);
  });

  it("offers one job's scenes in order, so picking from the top keeps them in order", () => {
    const scenes = [
      asset("scene_02", "image/png", "2026-12-04T10:00:00Z", "approved", "job_scenes"),
      asset("scene_01", "image/png", "2026-12-04T10:00:00Z", "approved", "job_scenes"),
      ...assets,
    ];
    expect(candidates(images, scenes).map((a) => a.id)).toEqual(["scene_01", "scene_02", "new_png", "old_png"]);
  });

  it("starts with the newest file for single-file roles only", () => {
    expect(initialSelection([images, narration, captions], assets)).toEqual({
      images: [],
      narration: ["wav"],
      captions: [],
    });
  });

  it("keeps the order files were picked in", () => {
    let picked = toggle([], "b", 3);
    picked = toggle(picked, "a", 3);
    picked = toggle(picked, "c", 3);
    expect(picked).toEqual(["b", "a", "c"]);
    expect(toggle(picked, "d", 3)).toEqual(["b", "a", "c"]); // full
    expect(toggle(picked, "a", 3)).toEqual(["b", "c"]);
  });

  it("builds the request and explains what is missing", () => {
    const done = buildInputs([images, narration, captions], { images: ["new_png", "old_png"], narration: ["wav"] });
    expect(done.problems).toEqual([]);
    expect(done.inputs).toEqual([
      { role: "images", asset_id: "new_png" },
      { role: "images", asset_id: "old_png" },
      { role: "narration", asset_id: "wav" },
    ]);
    const missing = buildInputs([images, narration], { images: [], narration: [] });
    expect(missing.problems).toEqual(["Images: choose 1 to 3 files.", "Narration: choose 1 file."]);
  });

  it("describes counts in words", () => {
    expect(countText(captions)).toBe("up to 1 file");
    expect(countText({ ...images, min_count: 2, max_count: 2 })).toBe("2 files");
    expect(roleLabel("scene_images")).toBe("Scene images");
  });
});
