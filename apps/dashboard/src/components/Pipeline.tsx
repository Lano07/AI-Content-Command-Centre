/** The production pipeline on a project page (Milestone 4): script, storyboard, production. */

import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type {
  ImageSource,
  ProductionOut,
  ProjectDetailOut,
  SceneTakesOut,
  ScriptOut,
  SourceOut,
  StoryboardOut,
} from "../api/types.gen";
import { formatDateTime, timeAgo } from "../lib/format";
import { safeUrl } from "../lib/links";
import { Link } from "../lib/router";
import { jobPath } from "../lib/routes";
import { useResource } from "../lib/useResource";
import { type ClaimView, ScriptView, StoryboardView } from "./Drafts";
import { Badge, Empty, Problem, Section } from "./ui";

export function newest<T extends { status: string; version: number }>(items: T[], status?: string): T | undefined {
  return items
    .filter((item) => !status || item.status === status)
    .reduce<T | undefined>((best, item) => (!best || item.version > best.version ? item : best), undefined);
}

export function claimsWithSources(script: ScriptOut, sources: SourceOut[]): ClaimView[] {
  const byId = new Map(sources.map((s) => [s.id, s]));
  return script.claims.map((claim) => ({
    text: claim.text,
    sources: claim.source_ids.flatMap((id) => {
      const source = byId.get(id);
      return source ? [{ id, title: source.title, url: source.url }] : [];
    }),
  }));
}

/** Request -> script -> storyboard -> production -> video, each with where it stands. */
export function PipelineSteps({ project }: { project: ProjectDetailOut }) {
  const script = newest(project.scripts);
  const storyboard = newest(project.storyboards);
  const production = project.productions.find((p) => p.status === "active");
  const request = project.requests[0];
  const steps: [string, string, string][] = [
    ["Request", request ? request.status : "none", request ? request.title : "started without a studio request"],
    ["Script", script ? script.status : "not_written", script ? `v${script.version}: ${script.title}` : "not written yet"],
    [
      "Storyboard",
      storyboard ? storyboard.status : "not_written",
      storyboard ? `v${storyboard.version}, ${storyboard.scenes.length} scenes` : "not made yet",
    ],
    ["Production", production ? production.stage : "not_started", production ? production.stage_message : "not started"],
  ];
  return (
    <ol className="pipeline-steps">
      {steps.map(([name, status, detail]) => (
        <li key={name}>
          <strong>{name}</strong> <Badge value={status} />
          <span className="muted"> {detail}</span>
        </li>
      ))}
    </ol>
  );
}

function Versions<T extends { id: string; version: number; status: string; created_at: string }>({
  items,
  current,
}: {
  items: T[];
  current: T;
}) {
  const others = items.filter((item) => item.id !== current.id);
  if (others.length === 0) return null;
  return (
    <details className="versions">
      <summary>Other versions ({others.length})</summary>
      <ul className="plain-list">
        {others.map((item) => (
          <li key={item.id}>
            v{item.version} <Badge value={item.status} />{" "}
            <span className="muted" title={formatDateTime(item.created_at)}>{timeAgo(item.created_at)}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

function ProduceForm({
  project,
  storyboard,
  onChanged,
}: {
  project: ProjectDetailOut;
  storyboard: StoryboardOut;
  onChanged: () => void;
}) {
  const profileSource = project.channel.profile?.image_source;
  const [images, setImages] = useState<ImageSource>(profileSource === "placeholder" ? "placeholder" : "sdxl");
  const music = project.assets.filter((a) => a.role === "music" && a.status === "approved");
  const [musicId, setMusicId] = useState("");
  const library = useResource((signal) => api.library.list({ status: "active" }, { signal }), []);
  const [trackId, setTrackId] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await action();
      onChanged();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  function produce(event: FormEvent) {
    event.preventDefault();
    void act(() => api.pipeline.produce(storyboard.id, { images, music_asset_id: musicId || null }));
  }

  return (
    <form onSubmit={produce} className="produce">
      <p>
        Storyboard v{storyboard.version} is approved. Producing creates the narration job and the image job(s); each
        waits for your approval.
      </p>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="produce-images">Scene images</label>
          <select id="produce-images" value={images} onChange={(e) => setImages(e.target.value as ImageSource)}>
            <option value="sdxl">SDXL on Kaggle's free GPU</option>
            <option value="placeholder">Placeholders (to try the pipeline)</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="produce-music">Music</label>
          <select id="produce-music" value={musicId} onChange={(e) => setMusicId(e.target.value)}>
            <option value="">No music</option>
            {music.map((asset) => (
              <option key={asset.id} value={asset.id}>
                {String(asset.metadata.title ?? asset.filename)}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="library-track">Add music from the library</label>
          <select id="library-track" value={trackId} onChange={(e) => setTrackId(e.target.value)}>
            <option value="">Choose a track</option>
            {(library.data ?? []).map((item) => (
              <option key={item.id} value={item.id}>
                {item.title} ({item.licence})
              </option>
            ))}
          </select>
          <button type="button" disabled={busy || !trackId}
            onClick={() =>
              act(async () => {
                const asset = await api.library.useInProject(project.id, trackId);
                setMusicId(asset.id);
                setTrackId("");
              })
            }>
            Add to this project
          </button>
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>
          Produce narration and images
        </button>
      </div>
    </form>
  );
}

/** Several takes per scene: click the one the video should use. */
export function TakePicker({ productionId }: { productionId: string }) {
  const loaded = useResource((signal) => api.pipeline.takes(productionId, { signal }), [productionId]);
  const [scenes, setScenes] = useState<SceneTakesOut[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const current = scenes ?? loaded.data;
  if (!current || !current.some((scene) => scene.takes.length > 1)) return null;

  async function choose(scene: number, assetId: string) {
    setBusy(true);
    setError(null);
    try {
      setScenes(await api.pipeline.chooseTakes(productionId, { [String(scene)]: assetId }));
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="takes">
      <h4>Choose a take for each scene</h4>
      <p className="hint">The highlighted take goes into the video. Only approved takes can be chosen.</p>
      {current.map((scene) => (
        <div key={scene.scene} className="take-row">
          <p className="muted">
            Scene {scene.scene}: {scene.visual}
          </p>
          <div className="take-options">
            {scene.takes.map((take) => (
              <button
                key={take.asset_id}
                type="button"
                className={take.asset_id === scene.chosen ? "take chosen" : "take"}
                aria-pressed={take.asset_id === scene.chosen}
                aria-label={`Scene ${scene.scene}, take ${take.take}`}
                disabled={busy || take.status !== "approved"}
                onClick={() => choose(scene.scene, take.asset_id)}
              >
                <img src={take.content_url} alt="" loading="lazy" />
                <span>Take {take.take}</span>
              </button>
            ))}
          </div>
        </div>
      ))}
      <Problem error={error} />
    </div>
  );
}

function ProductionCard({ production, onChanged }: { production: ProductionOut; onChanged: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const canRender = ["ready_to_render", "video_rejected", "render_failed"].includes(production.stage);

  async function render() {
    setBusy(true);
    setError(null);
    try {
      await api.pipeline.render(production.id);
      onChanged();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  const jobs: [string, string | null][] = [
    ["Narration", production.narration_job_id],
    ...production.image_job_ids.map((id, index): [string, string] => [`Images ${index + 1}`, id]),
    ["Video", production.render_job_id],
  ];
  return (
    <article className="card production" aria-label={`Production ${production.id}`}>
      <div className="card-header">
        <div>
          <h3>
            <Badge value={production.stage} /> {production.stage_message}
          </h3>
          <p className="muted">
            {production.image_source === "sdxl" ? "SDXL images" : "Placeholder images"}
            {production.settings.music_asset_id ? ", with music" : ""} · started by {production.created_by},{" "}
            {timeAgo(production.created_at)}
          </p>
        </div>
        {production.status === "superseded" ? <Badge value="superseded" /> : null}
      </div>
      <p className="job-links">
        {jobs
          .filter(([, id]) => id)
          .map(([name, id]) => (
            <Link key={id} to={jobPath(id as string)}>
              {name}
            </Link>
          ))}
      </p>
      {production.status === "active" &&
      ["ready_to_render", "video_rejected", "render_failed"].includes(production.stage) ? (
        <TakePicker productionId={production.id} />
      ) : null}
      {production.stage === "video_review" ? (
        <p>
          The video waits for you in <Link to="/approvals">Approvals</Link>, with its editorial checklist.
        </p>
      ) : null}
      <Problem error={error} />
      {canRender && production.status === "active" ? (
        <div className="actions">
          <button type="button" className="primary" disabled={busy} onClick={render}>
            {production.stage === "ready_to_render" ? "Render the video" : "Render again"}
          </button>
        </div>
      ) : null}
    </article>
  );
}

export function PipelineSections({ project, onChanged }: { project: ProjectDetailOut; onChanged: () => void }) {
  const script = newest(project.scripts);
  const storyboard = newest(project.storyboards);
  const approvedScript = newest(project.scripts, "approved");
  const approvedBoard = newest(project.storyboards, "approved");
  const active = project.productions.find((p) => p.status === "active");
  const canProduce =
    approvedBoard !== undefined &&
    approvedScript !== undefined &&
    approvedBoard.script_id === approvedScript.id &&
    (!active ||
      active.storyboard_id !== approvedBoard.id ||
      ["failed", "results_rejected", "blocked", "video_rejected", "render_failed"].includes(active.stage));

  if (project.scripts.length === 0 && project.storyboards.length === 0 && project.requests.length === 0) {
    return null;
  }
  return (
    <>
      <Section title="Pipeline">
        <PipelineSteps project={project} />
        {project.scripts.length === 0 ? (
          <p className="muted">
            Ask Claude Code to continue: "work on the open studio requests" or "continue the {project.title} production".
          </p>
        ) : null}
      </Section>

      {script ? (
        <Section title={`Script v${script.version}`} actions={<Badge value={script.status} />}>
          <ScriptView
            title={script.title}
            body={script.body}
            notes={script.notes}
            words={script.word_count}
            seconds={script.estimated_seconds}
            claims={claimsWithSources(script, project.sources)}
            checks={script.checks}
          />
          <Versions items={project.scripts} current={script} />
        </Section>
      ) : null}

      {storyboard ? (
        <Section title={`Storyboard v${storyboard.version}`} actions={<Badge value={storyboard.status} />}>
          <StoryboardView
            style={storyboard.style}
            negativePrompt={storyboard.negative_prompt}
            scenes={storyboard.scenes.map((scene) => ({ ...scene, speakerName: scene.speaker_name }))}
            checks={storyboard.checks}
            notes={storyboard.notes}
          />
          <Versions items={project.storyboards} current={storyboard} />
        </Section>
      ) : null}

      {project.sources.length > 0 ? (
        <Section title={`Sources (${project.sources.length})`}>
          <ul className="plain-list sources">
            {project.sources.map((source) => {
              const href = safeUrl(source.url);
              return (
                <li key={source.id}>
                  {href ? (
                    <a href={href} target="_blank" rel="noreferrer noopener">
                      {source.title}
                    </a>
                  ) : (
                    source.title
                  )}
                  <span className="muted">
                    {source.publisher ? ` · ${source.publisher}` : ""} · read {source.accessed_on}
                  </span>
                  {source.excerpt ? <blockquote className="excerpt">{source.excerpt}</blockquote> : null}
                </li>
              );
            })}
          </ul>
        </Section>
      ) : null}

      {approvedBoard || project.productions.length > 0 ? (
        <Section title="Production">
          {canProduce && approvedBoard ? (
            <ProduceForm project={project} storyboard={approvedBoard} onChanged={onChanged} />
          ) : null}
          {project.productions.length === 0 ? (
            canProduce ? null : <Empty>No production yet.</Empty>
          ) : (
            <div className="production-list">
              {project.productions.map((production) => (
                <ProductionCard key={production.id} production={production} onChanged={onChanged} />
              ))}
            </div>
          )}
        </Section>
      ) : null}
    </>
  );
}
