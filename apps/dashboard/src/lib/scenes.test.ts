import { describe, expect, it } from "vitest";
import type { SceneClipOut, SceneTakesOut } from "../api/types.gen";
import { animateRequest, clipsOfPicture, keepsPicture, stillScenes } from "./scenes";

function clip(asset_id: string, picture_asset_id: string, status = "approved"): SceneClipOut {
  return { asset_id, picture_asset_id, status, action: "", seconds: 3, seed: 1, content_url: "" };
}

function scene(number: number, more: Partial<SceneTakesOut> = {}): SceneTakesOut {
  return {
    scene: number,
    visual: "a fox",
    action: "the fox turns its head",
    chosen: "a",
    takes: [],
    chosen_clip: null,
    clips: [],
    clip_on_its_way: false,
    ...more,
  };
}

describe("moving scenes", () => {
  it("shows only the clips made from the picture the scene uses", () => {
    const both = scene(1, { clips: [clip("new", "b"), clip("old", "a")] });
    expect(clipsOfPicture(both).map((c) => c.asset_id)).toEqual(["old"]);
    expect(clipsOfPicture({ ...both, chosen: "b" }).map((c) => c.asset_id)).toEqual(["new"]);
  });

  it("offers a clip to scenes that show a picture, unless that was the choice", () => {
    const plain = scene(1);
    const playing = scene(2, { chosen_clip: "c", clips: [clip("c", "a")] });
    const onItsWay = scene(3, { clip_on_its_way: true });
    const kept = scene(4, { clips: [clip("c", "a")] });
    const rejected = scene(5, { clips: [clip("c", "a", "rejected")] });
    const noPicture = scene(6, { chosen: null });
    expect(keepsPicture(kept)).toBe(true);
    expect(keepsPicture(rejected)).toBe(false);
    const still = stillScenes([plain, playing, onItsWay, kept, rejected, noPicture]);
    expect(still.map((s) => s.scene)).toEqual([1, 5]);
  });

  it("sends only the movements the operator changed", () => {
    const scenes = [scene(1), scene(2), scene(3), scene(4, { action: "" })];
    const texts = { 1: "the fox leaps ", 2: "the fox turns its head", 3: " ", 4: "", 9: "not asked for" };
    expect(animateRequest(scenes, texts)).toEqual({
      scenes: [1, 2, 3, 4],
      actions: { "1": "the fox leaps", "3": "Gentle, natural movement" },
    });
  });
});
