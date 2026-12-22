/**
 * The editorial checklist of a finished video (ADR-028): automatic items worked out by the
 * server, items only the operator ticks, the synthetic-content decision, and the quality
 * reviewer's report. The server refuses to approve the video until it is complete.
 */

import { useEffect, useState } from "react";
import { api } from "../api/endpoints";
import type { ChecklistItemOut, EditorialOut } from "../api/types.gen";
import { asArray, asRecord, asText, formatDateTime } from "../lib/format";
import { useResource } from "../lib/useResource";
import { Badge, Loading, Problem } from "./ui";

function AutoItem({ item }: { item: ChecklistItemOut }) {
  return (
    <li className={`check check-${item.state}`}>
      <Badge value={item.state} /> <strong>{item.label}</strong>
      {item.detail ? <span className="muted"> · {item.detail}</span> : null}
    </li>
  );
}

function Report({ report }: { report: Record<string, unknown> }) {
  const findings = asArray(report.findings).map(asRecord);
  return (
    <div className="quality-report">
      <h4>
        Quality reviewer: <Badge value={asText(report.recommendation)} />
      </h4>
      <p>{asText(report.summary)}</p>
      {findings.length > 0 ? (
        <ul className="checks">
          {findings.map((finding, index) => (
            <li key={index}>
              <Badge value={asText(finding.severity)} /> <em>{asText(finding.area)}</em>: {asText(finding.text)}
            </li>
          ))}
        </ul>
      ) : null}
      <p className="muted">
        By {asText(report.by)}, {formatDateTime(asText(report.at))}. The report informs you; it decides nothing.
      </p>
    </div>
  );
}

export function EditorialChecklist({
  assetId,
  editable,
  onState,
}: {
  assetId: string;
  editable: boolean;
  onState?: (complete: boolean) => void;
}) {
  const loaded = useResource((signal) => api.editorial.get(assetId, { signal }), [assetId]);
  const [state, setState] = useState<EditorialOut | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  // What the operator just clicked, shown at once while the server saves it.
  const [shown, setShown] = useState<{ answers: Record<string, boolean>; synthetic?: boolean }>({ answers: {} });
  const current = state ?? loaded.data;

  useEffect(() => {
    if (current) onState?.(current.complete);
  }, [current, onState]);

  async function save(body: Parameters<typeof api.editorial.update>[1]) {
    setShown({ answers: body.answers ?? {}, synthetic: body.synthetic_media ?? undefined });
    setBusy(true);
    setError(null);
    try {
      setState(await api.editorial.update(assetId, body));
    } catch (caught) {
      setError(caught);
    } finally {
      setShown({ answers: {} });
      setBusy(false);
    }
  }

  if (!current) return loaded.error ? <Problem error={loaded.error} /> : <Loading what="Loading the checklist" />;
  const automatic = current.items.filter((i) => i.kind === "auto");
  const manual = current.items.filter((i) => i.kind === "manual");
  const name = `synthetic-${assetId}`;

  return (
    <div className="editorial" aria-label="Editorial checklist">
      <h3>Editorial checklist</h3>
      <ul className="checks">
        {automatic.map((item) => (
          <AutoItem key={item.key} item={item} />
        ))}
      </ul>
      <fieldset className="manual-items" disabled={!editable || busy}>
        <legend>You confirm</legend>
        {manual.map((item) => (
          <label key={item.key} className="check-row">
            <input
              type="checkbox"
              checked={shown.answers[item.key] ?? item.state === "checked"}
              onChange={(e) => save({ answers: { [item.key]: e.target.checked } })}
            />
            {item.label}
          </label>
        ))}
      </fieldset>
      <fieldset className="synthetic" disabled={!editable || busy}>
        <legend>YouTube's "altered or synthetic content" label</legend>
        <p className="hint">
          YouTube asks you to disclose content that looks realistic but was meaningfully made or changed by AI, such
          as a realistic scene that never happened. Animation, clearly unrealistic pictures and AI help with the
          script do not need it. Realistic AI pictures and clips usually do; watercolour or cartoon styles usually do not.
        </p>
        <label className="check-row">
          <input type="radio" name={name} checked={(shown.synthetic ?? current.synthetic_media) === true}
            onChange={() => save({ synthetic_media: true })} />
          Yes: label it as altered or synthetic when it is uploaded
        </label>
        <label className="check-row">
          <input type="radio" name={name} checked={(shown.synthetic ?? current.synthetic_media) === false}
            onChange={() => save({ synthetic_media: false })} />
          No label needed
        </label>
      </fieldset>
      {Object.keys(current.report).length > 0 ? (
        <Report report={current.report} />
      ) : (
        <p className="muted">No quality report yet (Claude Code's quality reviewer can add one).</p>
      )}
      <Problem error={error} />
      {current.complete ? (
        <p className="notice success">The checklist is complete: the video can be approved.</p>
      ) : (
        <div className="notice warning">
          <p>Still needed before the video can be approved:</p>
          <ul>
            {current.missing.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
