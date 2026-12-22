/** The production pipeline on a project page (Milestone 4): script, storyboard, production. */

import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type {
  ImageSource,
  ProductionOut,
  ProjectDetailOut,
  ScriptOut,
  SourceOut,
  StoryboardOut,
} from "../api/types.gen";
import { formatDateTime, timeAgo } from "../lib/format";
import { safeUrl } from "../lib/links";
import { Link } from "../lib/router";
import { jobPath } from "../lib/routes";
import { RENDER_STAGES, SCENE_STAGES } from "../lib/scenes";
import { useResource } from "../lib/useResource";
import { type ClaimView, ScriptView, StoryboardView } from "./Drafts";
import { ScenePicker } from "./Scenes";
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
  const episode = storyboard.scenes.some((scene) => scene.cast.length > 0);
  const [moving, setMoving] = useState(project.channel.profile?.moving_scenes !== false);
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
    const moving_scenes = images === "sdxl" && !episode ? moving : null; // null: not a choice here
    void act(() => api.pipeline.produce(storyboard.id, { images, music_asset_id: musicId || null, moving_scenes }));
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
      {images === "sdxl" && !episode ? (
        <label className="check-row">
          <input type="checkbox" checked={moving} onChange={(e) => setMoving(e.target.checked)} />
          <span>
            Moving scenes: after you choose the pictures, turn them into short video clips.{" "}
            <span className="muted">You can still render with the pictures instead.</span>
          </span>
        </label>
      ) : null}
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>
          Produce narration and images
        </button>
      </div>
    </form>
  );
}

const RENDER_LABELS: Record<string, string> = {
  ready_to_animate: "Render with the still pictures",
  video_rejected: "Render again",
  render_failed: "Render again",
};

function ProductionCard({ production, onChanged }: { production: ProductionOut; onChanged: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const active = production.status === "active";
  const canRender = active && RENDER_STAGES.includes(production.stage);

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
    ...production.clip_job_ids.map((id, index): [string, string] => [`Clips ${index + 1}`, id]),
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
      {["clips_approval", "clips_review"].includes(production.stage) ? (
        <p>
          The {production.stage === "clips_review" ? "clips wait" : "clip job waits"} for you in{" "}
          <Link to="/approvals">Approvals</Link>.
        </p>
      ) : null}
      {active && SCENE_STAGES.includes(production.stage) ? (
        <ScenePicker production={production} onChanged={onChanged} />
      ) : null}
      {production.stage === "video_review" ? (
        <p>
          The video waits for you in <Link to="/approvals">Approvals</Link>, with its editorial checklist.
        </p>
      ) : null}
      <Problem error={error} />
      {canRender ? (
        <div className="actions">
          <button type="button" className={production.stage === "ready_to_animate" ? "" : "primary"} disabled={busy}
            onClick={render}>
            {RENDER_LABELS[production.stage] ?? "Render the video"}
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
