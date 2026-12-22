import { type ReactNode, useCallback, useState } from "react";
import { api } from "../api/endpoints";
import type { ApprovalOut } from "../api/types.gen";
import { AssetPreview, type PreviewAsset } from "../components/AssetPreview";
import { CharacterVersionView } from "../components/Characters";
import { type CheckView, Checks, type ClaimView, type SceneView, ScriptView, StoryboardView } from "../components/Drafts";
import { EditorialChecklist } from "../components/EditorialChecklist";
import {
  Badge,
  Empty,
  KeyValues,
  Loading,
  Notice,
  PageHeader,
  Problem,
  Reasons,
  Section,
} from "../components/ui";
import { asArray, asRecord, asText, formatBytes, formatDateTime, sentence, timeAgo } from "../lib/format";
import { Link } from "../lib/router";
import { jobPath, projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

function reasonsOf(value: unknown): { code: string; message: string }[] {
  return asArray(value).map((item) => {
    const record = asRecord(item);
    return { code: asText(record.code), message: asText(record.message) };
  });
}

function previewAssets(value: unknown): PreviewAsset[] {
  return asArray(value).map((item) => {
    const record = asRecord(item);
    return {
      id: asText(record.id),
      filename: asText(record.filename),
      media_type: asText(record.media_type),
      size_bytes: Number(record.size_bytes ?? 0),
      role: asText(record.role),
      caption: asText(record.caption),
    };
  });
}

/** A parameter's value; a list of texts (such as scenes) is shown as a numbered list. */
function parameterValue(value: unknown): ReactNode {
  if (Array.isArray(value) && value.length > 0 && value.every((item) => typeof item === "string")) {
    return (
      <ol className="scene-list">
        {value.map((item, index) => (
          <li key={index}>{item}</li>
        ))}
      </ol>
    );
  }
  return asText(value);
}

function checksOf(value: unknown): CheckView[] {
  return asArray(value).map((item) => {
    const record = asRecord(item);
    return { code: asText(record.code), severity: asText(record.severity), message: asText(record.message) };
  });
}

function claimsOf(value: unknown): ClaimView[] {
  return asArray(value).map((item) => {
    const record = asRecord(item);
    return {
      text: asText(record.text),
      sources: asArray(record.sources).map((source) => {
        const s = asRecord(source);
        return { id: asText(s.id), title: asText(s.title), url: asText(s.url) };
      }),
    };
  });
}

function scenesOf(value: unknown): SceneView[] {
  return asArray(value).map((item) => {
    const record = asRecord(item);
    return {
      narration: asText(record.narration),
      visual: asText(record.visual),
      notes: asText(record.notes),
      words: Number(record.words ?? 0),
      motion: asText(record.motion) || "auto",
      action: asText(record.action),
      speakerName: asText(record.speaker_name),
      cast: asArray(record.cast).map((member) => {
        const m = asRecord(member);
        return { character: asText(m.character), pose: asText(m.pose), position: asText(m.position) };
      }),
    };
  });
}

/** The finished video among a job's results, if any: it needs the editorial checklist.
 * Scene clips (role "clips") are ingredients of a video, so they need none. */
export function videoOf(assets: PreviewAsset[]): PreviewAsset | undefined {
  return assets.find((asset) => asset.role === "video" && asset.media_type.startsWith("video/"));
}

/** Input files listed on a generation request ({role, asset_id, filename, ...}). */
function inputAssets(value: unknown): PreviewAsset[] {
  return previewAssets(asArray(value).map((item) => ({ ...asRecord(item), id: asRecord(item).asset_id })));
}

function ApprovalDetails({
  approval,
  onChecklist,
}: {
  approval: ApprovalOut;
  onChecklist: (complete: boolean) => void;
}) {
  const details = asRecord(approval.details);
  switch (approval.action) {
    case "approve_script":
      return (
        <ScriptView
          title={asText(details.title)}
          body={asText(details.body)}
          notes={asText(details.notes)}
          words={Number(details.word_count ?? 0)}
          seconds={Number(details.estimated_seconds ?? 0)}
          claims={claimsOf(details.claims)}
          checks={checksOf(details.checks)}
        />
      );
    case "approve_storyboard":
      return (
        <StoryboardView
          style={asText(details.style)}
          negativePrompt={asText(details.negative_prompt)}
          scenes={scenesOf(details.scenes)}
          checks={checksOf(details.checks)}
          notes={asText(details.notes)}
        />
      );
    case "run_generation": {
      const parameters = asRecord(details.parameters);
      const inputs = inputAssets(details.inputs);
      return (
        <>
          <KeyValues
            items={[
              ["Workflow", <code>{asText(details.workflow_id)}</code>],
              ["Provider", `${asText(details.provider_id)} (${asText(details.provider_cost_class)})`],
              ["Model", asText(details.model_id) || "-"],
            ]}
          />
          {inputs.length > 0 ? (
            <>
              <h3>Input files</h3>
              <div className="assets">
                {inputs.map((asset) => (
                  <AssetPreview key={`${asset.role}-${asset.id}`} asset={asset} />
                ))}
              </div>
            </>
          ) : null}
          <h3>Parameters</h3>
          <KeyValues
            items={Object.entries(parameters).map(([key, value]): [string, ReactNode] => [key, parameterValue(value)])}
          />
          <Reasons reasons={[]} warnings={reasonsOf(details.warnings)} />
        </>
      );
    }
    case "accept_result": {
      const metrics = Object.entries(asRecord(details.metrics));
      const assets = previewAssets(details.assets);
      const video = videoOf(assets);
      return (
        <>
          <div className="assets">
            {assets.map((asset) => (
              <AssetPreview key={asset.id} asset={asset} />
            ))}
          </div>
          {video ? (
            <EditorialChecklist assetId={video.id} editable={approval.status === "pending"} onState={onChecklist} />
          ) : null}
          {assets.some((asset) => asset.role === "clips") && approval.status === "pending" ? (
            <Notice>
              Watch for faces that change, extra limbs and flicker. If most clips are good, approve: on the project
              page you can still keep a scene's picture, or make its clip again. Rejecting drops all of these clips.
            </Notice>
          ) : null}
          {metrics.length > 0 ? (
            <>
              <h3>Metrics</h3>
              <KeyValues items={metrics.map(([key, value]): [string, ReactNode] => [key, asText(value)])} />
            </>
          ) : null}
        </>
      );
    }
    case "approve_character": {
      const voice = asRecord(details.voice);
      return (
        <>
          <CharacterVersionView
            version={{
              description: asText(details.description),
              personality: asText(details.personality),
              palette: asArray(details.palette).map((c) => ({ name: asText(asRecord(c).name), hex: asText(asRecord(c).hex) })),
              voice: { voice: asText(voice.voice), speed: Number(voice.speed ?? 1) },
              relationships: asArray(details.relationships).map((r) => ({
                name: asText(asRecord(r).name),
                relation: asText(asRecord(r).relation),
              })),
              poses: asArray(details.poses).map((pose) => ({ name: asText(asRecord(pose).name), assetId: asText(asRecord(pose).id) })),
              notes: asText(details.notes),
            }}
          />
          <h3>Checks</h3>
          <Checks checks={checksOf(details.checks)} empty="No concerns." />
        </>
      );
    }
    case "upload_private":
      return (
        <>
          <KeyValues
            items={[
              ["YouTube channel", `${asText(details.youtube_channel)} (${asText(details.youtube_channel_id)})`],
              ["Title", asText(details.title)],
              ["Description", <div className="pre-wrap">{asText(details.description) || "-"}</div>],
              ["Tags", asArray(details.tags).map(asText).join(", ") || "-"],
              ["Category", asText(details.category)],
              ["Privacy", "Private"],
              ["Made for kids", details.made_for_kids ? "Yes (the channel's audience)" : "No (the channel's audience)"],
              ["AI label", details.synthetic_media ? "Yes: altered or synthetic content" : "No"],
              ["Language", asText(details.language)],
              ["Video", `${asText(details.video)} (${formatBytes(Number(details.size_bytes ?? 0))})`],
            ]}
          />
          {details.asset_id ? (
            <AssetPreview
              asset={{
                id: asText(details.asset_id),
                filename: asText(details.video),
                media_type: asText(details.media_type) || "video/mp4",
                size_bytes: Number(details.size_bytes ?? 0),
                role: "video",
              }}
            />
          ) : null}
        </>
      );
    case "enable_trial_provider":
      return (
        <>
          <Notice tone="warning">
            Trial credits can turn into charges. Approve only if no payment method is attached to
            this account.
          </Notice>
          <KeyValues
            items={[
              ["Provider", asText(details.provider_id)],
              ["Cost class", asText(details.cost_class)],
              ["Source", asText(details.source)],
              ["Note", asText(details.note)],
            ]}
          />
        </>
      );
    default:
      return <pre className="code-block">{JSON.stringify(details, null, 2)}</pre>;
  }
}

function ApprovalCard({ approval, onDecided }: { approval: ApprovalOut; onDecided: () => void }) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  // null: no checklist on this card; false/true: a video waits for its checklist.
  const [checklist, setChecklist] = useState<boolean | null>(null);
  const onChecklist = useCallback((complete: boolean) => setChecklist(complete), []);
  const pending = approval.status === "pending";

  async function decide(decision: "approve" | "reject") {
    setBusy(true);
    setError(null);
    try {
      await api.approvals.decide(approval.id, { decision, note });
      onDecided();
    } catch (caught) {
      setError(caught);
      setBusy(false);
    }
  }

  return (
    <article className="card approval" aria-labelledby={`approval-${approval.id}`}>
      <div className="card-header">
        <div>
          <p className="eyebrow">{sentence(approval.action)}</p>
          <h2 id={`approval-${approval.id}`}>{approval.title}</h2>
          <p className="muted">
            {approval.summary}
            <br />
            Requested by {approval.requested_by}, <span title={formatDateTime(approval.requested_at)}>{timeAgo(approval.requested_at)}</span>
            {approval.subject_type === "job" ? (
              <>
                {" "}· <Link to={jobPath(approval.subject_id)}>job</Link>
              </>
            ) : null}
            {approval.project_id ? (
              <>
                {" "}· <Link to={projectPath(approval.project_id)}>project</Link>
              </>
            ) : null}
          </p>
        </div>
        <Badge value={approval.status} />
      </div>
      <ApprovalDetails approval={approval} onChecklist={onChecklist} />
      {pending ? (
        <div className="decision">
          <label htmlFor={`note-${approval.id}`}>Note (optional, kept in the audit log)</label>
          <textarea
            id={`note-${approval.id}`}
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <Problem error={error} />
          <div className="actions">
            <button type="button" className="primary" disabled={busy || checklist === false}
              title={checklist === false ? "Complete the editorial checklist first" : undefined}
              onClick={() => decide("approve")}>
              Approve
            </button>
            <button type="button" className="danger" disabled={busy} onClick={() => decide("reject")}>
              Reject
            </button>
          </div>
        </div>
      ) : (
        <p className="muted">
          {sentence(approval.status)} by {approval.decided_by ?? "-"} {timeAgo(approval.decided_at)}
          {approval.decision_note ? `: "${approval.decision_note}"` : ""}
        </p>
      )}
    </article>
  );
}

export function ApprovalsPage({ onDecided }: { onDecided?: () => void }) {
  const [showDecided, setShowDecided] = useState(false);
  const approvals = useResource(
    (signal) =>
      showDecided
        ? api.approvals.list({ limit: 50 }, { signal }).then((rows) => rows.filter((a) => a.status !== "pending"))
        : api.approvals.list({ status: "pending" }, { signal }),
    [showDecided],
    5000,
  );
  return (
    <>
      <PageHeader
        title="Approvals"
        subtitle="Requests that need your decision. Agents and workers can ask; only you decide."
        actions={
          <div className="filters" role="group" aria-label="Which approvals">
            <button type="button" className={showDecided ? "chip" : "chip selected"} aria-pressed={!showDecided} onClick={() => setShowDecided(false)}>
              Waiting
            </button>
            <button type="button" className={showDecided ? "chip selected" : "chip"} aria-pressed={showDecided} onClick={() => setShowDecided(true)}>
              Decided
            </button>
          </div>
        }
      />
      <Problem error={approvals.error} />
      {approvals.data === undefined ? (
        <Loading />
      ) : approvals.data.length === 0 ? (
        <Section title={showDecided ? "Decided" : "Waiting"}>
          <Empty>{showDecided ? "Nothing decided yet." : "Nothing is waiting for you."}</Empty>
        </Section>
      ) : (
        approvals.data.map((approval) => (
          <ApprovalCard
            key={approval.id}
            approval={approval}
            onDecided={() => {
              approvals.reload();
              onDecided?.();
            }}
          />
        ))
      )}
    </>
  );
}
