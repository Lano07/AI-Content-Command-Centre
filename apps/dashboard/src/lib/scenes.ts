/** Moving scenes: which scenes play a clip, and which could get one (ADR-037). */

import type { AnimateRequest, SceneClipOut, SceneTakesOut } from "../api/types.gen";

/** Stages in which the video can be rendered. */
export const RENDER_STAGES = ["ready_to_animate", "clips_failed", "ready_to_render", "video_rejected", "render_failed"];

/** Stages in which takes are chosen and scenes brought to life. */
export const SCENE_STAGES = [...RENDER_STAGES, "clips_approval", "animating", "clips_review"];

/** The clips made from the picture the scene uses: a clip belongs to its picture. */
export function clipsOfPicture(scene: SceneTakesOut): SceneClipOut[] {
  return scene.clips.filter((clip) => clip.picture_asset_id === scene.chosen);
}

/** The scene has a good clip, but the operator chose its still picture. */
export function keepsPicture(scene: SceneTakesOut): boolean {
  return scene.chosen_clip === null && clipsOfPicture(scene).some((clip) => clip.status === "approved");
}

/** Scenes that could be brought to life now: a picture, and no clip of it yet. */
export function stillScenes(scenes: SceneTakesOut[]): SceneTakesOut[] {
  return scenes.filter(
    (scene) => scene.chosen !== null && scene.chosen_clip === null && !scene.clip_on_its_way && !keepsPicture(scene),
  );
}

/** The request for these scenes, with the movements the operator reworded. */
export function animateRequest(scenes: SceneTakesOut[], texts: Record<number, string>): AnimateRequest {
  const actions: Record<string, string> = {};
  for (const scene of scenes) {
    const text = texts[scene.scene]?.trim();
    // Untouched: the storyboard's own words. Cleared: the operator wants them out.
    if (text !== undefined && text !== scene.action) {
      actions[String(scene.scene)] = text || "Gentle, natural movement";
    }
  }
  return { scenes: scenes.map((scene) => scene.scene), actions };
}
