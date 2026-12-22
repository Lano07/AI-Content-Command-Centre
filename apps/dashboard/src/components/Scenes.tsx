/** A production's scenes: choose each scene's picture, and bring it to life as a short clip. */

import { useState } from "react";
import { api } from "../api/endpoints";
import type { ProductionOut, SceneTakesOut, TakeChoices } from "../api/types.gen";
import { animateRequest, clipsOfPicture, stillScenes } from "../lib/scenes";
import { useResource } from "../lib/useResource";
import { Badge, Problem } from "./ui";

/** Longest text the API takes for what moves in a scene. */
const ACTION_LIMIT = 400;

function Movement({
  scene,
  busy,
  onChoose,
}: {
  scene: SceneTakesOut;
  busy: boolean;
  onChoose: (clip: string | null) => void;
}) {
  const clips = clipsOfPicture(scene);
  if (clips.length === 0) return null;
  const still = scene.chosen_clip === null;
  return (
    <div role="group" aria-label={`Scene ${scene.scene}, movement`}>
      <p className="hint">Movement</p>
      <div className="take-options">
        <button type="button" className={still ? "take chosen" : "take"} aria-pressed={still} disabled={busy || still}
          onClick={() => onChoose(null)}>
          <span className="still-option">Still picture, with a camera move</span>
        </button>
        {clips.map((clip, index) => {
          const chosen = clip.asset_id === scene.chosen_clip;
          const name = `Clip ${clips.length - index}`; // the newest comes first
          return (
            <div key={clip.asset_id} className={chosen ? "take chosen" : "take"}>
              <video controls muted loop playsInline preload="metadata" src={`${clip.content_url}#t=0.1`}
                title={clip.action} aria-label={`Scene ${scene.scene}, ${name}: ${clip.action}`} />
              {clip.status === "approved" ? (
                <button type="button" aria-pressed={chosen} disabled={busy || chosen}
                  onClick={() => onChoose(clip.asset_id)}>
                  {chosen ? `${name} plays` : `Use ${name.toLowerCase()}`}
                </button>
              ) : (
                <Badge value={clip.status} />
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function ScenePicker({ production, onChanged }: { production: ProductionOut; onChanged: () => void }) {
  const waiting = ["clips_approval", "animating", "clips_review"].includes(production.stage);
  const loaded = useResource(
    (signal) => api.pipeline.takes(production.id, { signal }),
    [production.id, production.stage, production.updated_at],
    waiting ? 10000 : undefined,
  );
  const [texts, setTexts] = useState<Record<number, string>>({});
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const canMove = production.image_source === "sdxl" && !production.settings.animated;
  const scenes = loaded.data;
  if (!scenes) return <Problem error={loaded.error} />;
  if (!canMove && !scenes.some((scene) => scene.takes.length > 1)) return null;

  async function act(action: () => Promise<unknown>, done: () => void) {
    setBusy(true);
    setError(null);
    try {
      await action();
      done();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }
  const choose = (body: TakeChoices) =>
    act(
      () => api.pipeline.chooseTakes(production.id, body),
      () => {
        loaded.reload();
        onChanged(); // the production's own line says how many scenes move
      },
    );
  const animate = (chosen: SceneTakesOut[]) =>
    act(() => api.pipeline.animate(production.id, animateRequest(chosen, texts)), onChanged);

  const still = stillScenes(scenes);
  const everyScene = still.length === scenes.length;
  return (
    <div className="takes">
      <h4>{canMove ? "Choose the pictures and bring them to life" : "Choose a take for each scene"}</h4>
      <p className="hint">
        {canMove
          ? "Each picture can become a short video clip, made on Kaggle's free GPU. Clips use a good part of your free weekly hours, so try one scene first. A scene without a clip shows its picture with a camera move."
          : "The highlighted take goes into the video. Only approved takes can be chosen."}
      </p>
      {canMove ? (
        <p className="hint">
          {'When you say what moves, keep the subject in the picture: let it come closer, or add "the camera follows it".'}
        </p>
      ) : null}
      {canMove && still.length > 1 ? (
        <div className="actions">
          <button type="button" className={production.stage === "ready_to_animate" ? "primary" : ""} disabled={busy}
            onClick={() => animate(still)}>
            {everyScene ? `Bring all ${still.length} scenes to life` : `Bring the other ${still.length} scenes to life`}
          </button>
        </div>
      ) : null}
      {scenes.map((scene) => {
        const key = String(scene.scene);
        const id = `action-${production.id}-${key}`;
        return (
          <div key={key} className="take-row">
            <p className="muted">
              Scene {key}: {scene.visual}
            </p>
            <div className="scene-choices">
              <div role="group" aria-label={`Scene ${key}, picture`}>
                {clipsOfPicture(scene).length > 0 ? <p className="hint">Picture</p> : null}
                <div className="take-options">
                  {scene.takes.map((take) => (
                    <button
                      key={take.asset_id}
                      type="button"
                      className={take.asset_id === scene.chosen ? "take chosen" : "take"}
                      aria-pressed={take.asset_id === scene.chosen}
                      aria-label={`Scene ${key}, take ${take.take}`}
                      disabled={busy || scene.clip_on_its_way || take.status !== "approved"}
                      onClick={() => choose({ choices: { [key]: take.asset_id } })}
                    >
                      <img src={take.content_url} alt="" loading="lazy" />
                      <span>Take {take.take}</span>
                    </button>
                  ))}
                </div>
              </div>
              <Movement scene={scene} busy={busy} onChoose={(clip) => choose({ clips: { [key]: clip } })} />
            </div>
            {!canMove ? null : scene.clip_on_its_way ? (
              <p className="muted">A clip of this scene is on its way.</p>
            ) : (
              <form
                className="bring-to-life"
                onSubmit={(event) => {
                  event.preventDefault();
                  void animate([scene]);
                }}
              >
                <label htmlFor={id}>What moves in scene {key}?</label>
                <input id={id} maxLength={ACTION_LIMIT} placeholder="Blank: gentle, natural movement"
                  value={texts[scene.scene] ?? scene.action}
                  onChange={(event) => setTexts((previous) => ({ ...previous, [scene.scene]: event.target.value }))} />
                <button type="submit" disabled={busy || scene.chosen === null}>
                  {clipsOfPicture(scene).length > 0 ? "Make another clip" : "Bring this scene to life"}
                </button>
              </form>
            )}
          </div>
        );
      })}
      <Problem error={error ?? loaded.error} />
    </div>
  );
}
