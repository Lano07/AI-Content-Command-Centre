/** How scripts, storyboards and their checks look, on approval cards and project pages. */

import { safeUrl } from "../lib/links";
import { Badge, KeyValues } from "./ui";

export interface CheckView {
  code: string;
  severity: string;
  message: string;
}

export interface ClaimView {
  text: string;
  sources: { id: string; title: string; url: string }[];
}

export interface SceneView {
  narration: string;
  visual: string;
  notes: string;
  words: number;
  motion?: string;
  /** What moves when the scene becomes a video clip. */
  action?: string;
  /** Episodes (Milestone 5): who speaks the scene, and who is on screen. */
  speakerName?: string | null;
  cast?: { character: string; pose: string; position: string }[];
}

export function Checks({ checks, empty }: { checks: CheckView[]; empty?: string }) {
  if (checks.length === 0) return empty ? <p className="muted">{empty}</p> : null;
  return (
    <ul className="checks">
      {checks.map((check, index) => (
        <li key={`${check.code}-${index}`} className={`check check-${check.severity}`}>
          <Badge value={check.severity} /> {check.message}
        </li>
      ))}
    </ul>
  );
}

export function ScriptView({
  title,
  body,
  notes,
  words,
  seconds,
  claims,
  checks,
}: {
  title: string;
  body: string;
  notes: string;
  words: number;
  seconds: number;
  claims: ClaimView[];
  checks: CheckView[];
}) {
  return (
    <div className="script">
      <KeyValues
        items={[
          ["Title", title],
          ["Length", `${words} words, about ${Math.round(seconds)} s`],
          ["Writer's notes", notes],
        ]}
      />
      <h3>Narration</h3>
      <blockquote className="narration">
        {body.split(/\n\s*\n/).map((paragraph, index) => (
          <p key={index}>{paragraph}</p>
        ))}
      </blockquote>
      <h3>Stated facts ({claims.length})</h3>
      {claims.length === 0 ? (
        <p className="muted">The script states no facts that need a source.</p>
      ) : (
        <ul className="claims">
          {claims.map((claim, index) => (
            <li key={index}>
              {claim.text}{" "}
              {claim.sources.length === 0 ? (
                <Badge value="warning" text="no source" />
              ) : (
                claim.sources.map((source) => {
                  const href = safeUrl(source.url);
                  return (
                    <span key={source.id} className="source-link">
                      {href ? (
                        <a href={href} target="_blank" rel="noreferrer noopener">
                          {source.title}
                        </a>
                      ) : (
                        source.title
                      )}
                    </span>
                  );
                })
              )}
            </li>
          ))}
        </ul>
      )}
      <h3>Checks</h3>
      <Checks checks={checks} empty="No length or originality concerns." />
    </div>
  );
}

export function StoryboardView({
  style,
  negativePrompt,
  scenes,
  checks,
  notes,
}: {
  style: string;
  negativePrompt: string;
  scenes: SceneView[];
  checks: CheckView[];
  notes: string;
}) {
  return (
    <div className="storyboard">
      <KeyValues
        items={[
          ["Look of every scene", style],
          ["Avoid", negativePrompt],
          ["Notes", notes],
        ]}
      />
      <div className="table-wrap">
        <table className="scenes">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Narration</th>
              <th scope="col">Picture</th>
            </tr>
          </thead>
          <tbody>
            {scenes.map((scene, index) => (
              <tr key={index}>
                <td>{index + 1}</td>
                <td>
                  {scene.speakerName ? <strong>{scene.speakerName}: </strong> : null}
                  {scene.narration} <span className="muted">({scene.words} words)</span>
                </td>
                <td>
                  {scene.visual}
                  {scene.notes ? <span className="muted"> · {scene.notes}</span> : null}
                  {scene.motion && scene.motion !== "auto" ? (
                    <span className="muted"> · camera: {scene.motion.replace("_", " ")}</span>
                  ) : null}
                  {scene.action ? <div className="action-line">Moves: {scene.action}</div> : null}
                  {scene.cast && scene.cast.length > 0 ? (
                    <div className="cast-line">
                      On screen:{" "}
                      {scene.cast.map((m) => `${m.character} (${m.pose}, ${m.position})`).join(", ")}
                    </div>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3>Checks</h3>
      <Checks checks={checks} empty="No concerns." />
    </div>
  );
}
