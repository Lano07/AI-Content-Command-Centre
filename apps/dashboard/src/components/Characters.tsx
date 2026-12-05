/** How a character version looks: on the Characters page and on its approval card. */

import { KeyValues } from "./ui";

export interface ColourView {
  name: string;
  hex: string;
}

export interface PoseView {
  name: string;
  assetId: string;
}

export interface VersionView {
  description: string;
  personality: string;
  palette: ColourView[];
  voice: { voice: string; speed: number };
  relationships: { name: string; relation: string }[];
  poses: PoseView[];
  notes: string;
}

/** A colour swatch drawn with SVG (presentation attributes, so no inline style is needed). */
export function Swatch({ colour }: { colour: ColourView }) {
  const fill = /^#[0-9A-Fa-f]{6}$/.test(colour.hex) ? colour.hex : "#000000";
  return (
    <span className="swatch">
      <svg width="18" height="18" aria-hidden="true">
        <rect width="18" height="18" rx="4" fill={fill} />
      </svg>
      {colour.name} <span className="muted">{colour.hex}</span>
    </span>
  );
}

export function Poses({ poses }: { poses: PoseView[] }) {
  if (poses.length === 0) return <p className="muted">No poses yet.</p>;
  return (
    <ul className="poses">
      {poses.map((pose) => (
        <li key={`${pose.name}-${pose.assetId}`}>
          <img src={`/api/assets/${pose.assetId}/content`} alt={`Pose: ${pose.name}`} loading="lazy" />
          <span>{pose.name}</span>
        </li>
      ))}
    </ul>
  );
}

/** "af_bella" -> "American female (af_bella)" */
export function voiceLabel(voice: string, speed: number): string {
  const accent = voice.startsWith("b") ? "British" : "American";
  const gender = voice.charAt(1) === "m" ? "male" : "female";
  return `${accent} ${gender} (${voice}), speed ${speed}`;
}

export function CharacterVersionView({ version }: { version: VersionView }) {
  return (
    <div className="character-version">
      <Poses poses={version.poses} />
      <KeyValues
        items={[
          ["Look", version.description],
          ["Personality", version.personality || "-"],
          ["Voice", voiceLabel(version.voice.voice, version.voice.speed)],
          [
            "Colours",
            version.palette.length === 0 ? (
              "-"
            ) : (
              <span className="swatches">
                {version.palette.map((colour) => (
                  <Swatch key={`${colour.name}-${colour.hex}`} colour={colour} />
                ))}
              </span>
            ),
          ],
          [
            "Relationships",
            version.relationships.map((r) => `${r.relation}: ${r.name}`).join("; ") || "-",
          ],
          ["Notes", version.notes || "-"],
        ]}
      />
    </div>
  );
}
