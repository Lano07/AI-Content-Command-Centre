import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { ChannelOut, CharacterOut, CharacterVersionOut } from "../api/types.gen";
import { CharacterVersionView, type VersionView } from "../components/Characters";
import { Checks } from "../components/Drafts";
import { Badge, Empty, Loading, Notice, PageHeader, Problem, Section } from "../components/ui";
import { timeAgo } from "../lib/format";
import { Link } from "../lib/router";
import { projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

export function versionView(version: CharacterVersionOut, names: Map<string, string>): VersionView {
  return {
    description: version.description,
    personality: version.personality,
    palette: version.palette,
    voice: version.voice,
    relationships: version.relationships.map((r) => ({
      name: names.get(r.character_id) ?? r.character_id,
      relation: r.relation,
    })),
    poses: version.poses.map((p) => ({ name: p.name, assetId: p.asset_id })),
    notes: version.notes,
  };
}

/** Pose descriptions typed one per line. */
export function poseLines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

function NewCharacterForm({ channels, onCreated }: { channels: ChannelOut[]; onCreated: () => void }) {
  const [channelId, setChannelId] = useState(channels[0]?.id ?? "");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.characters.create({ channel_id: channelId, name: name.trim(), description: description.trim() });
      setName("");
      setDescription("");
      onCreated();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-label="New character">
      <div className="form-grid">
        <div className="field">
          <label htmlFor="character-channel">Channel</label>
          <select id="character-channel" value={channelId} onChange={(e) => setChannelId(e.target.value)}>
            {channels.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="character-name">Name</label>
          <input id="character-name" required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field field-wide">
          <label htmlFor="character-description">What the character looks like</label>
          <textarea id="character-description" rows={2} minLength={10} maxLength={1000} required value={description}
            placeholder="a small round blue robot with a yellow antenna and big kind eyes"
            onChange={(e) => setDescription(e.target.value)} />
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !channelId || !name.trim() || description.trim().length < 10}>
          Create character
        </button>
      </div>
    </form>
  );
}

function PoseSheetForm({ character, onDone }: { character: CharacterOut; onDone: (message: string) => void }) {
  const [text, setText] = useState("standing and smiling\nwaving hello\nsurprised, hands up");
  const [takes, setTakes] = useState(2);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const poses = poseLines(text);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const job = await api.characters.drawPoses(character.id, { poses, takes });
      onDone(job.status === "awaiting_approval" ? "The pose sheet job waits for your approval." : `Pose sheet job: ${job.status}.`);
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-label={`Draw ${character.name}`}>
      <div className="form-grid">
        <div className="field field-wide">
          <label htmlFor={`poses-${character.id}`}>Poses, one per line (2 to 4)</label>
          <textarea id={`poses-${character.id}`} rows={3} value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor={`takes-${character.id}`}>Sheets to choose from</label>
          <input id={`takes-${character.id}`} type="number" min={1} max={4} value={takes}
            onChange={(e) => setTakes(Number(e.target.value))} />
          <small className="hint">Each sheet uses a few minutes of your free Kaggle GPU time.</small>
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" disabled={busy || poses.length < 2 || poses.length > 4}>
          Draw a pose sheet on Kaggle
        </button>
      </div>
    </form>
  );
}

function CharacterCard({
  character,
  names,
  onChanged,
}: {
  character: CharacterOut;
  names: Map<string, string>;
  onChanged: () => void;
}) {
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [drawing, setDrawing] = useState(false);
  const current = character.versions.find((v) => v.version === character.current_version);
  const pending = character.versions.find((v) => v.status === "pending_approval");

  async function setStatus(status: "active" | "retired") {
    setError(null);
    try {
      await api.characters.update(character.id, { status });
      onChanged();
    } catch (caught) {
      setError(caught);
    }
  }

  return (
    <article className="character-card" aria-label={`Character: ${character.name}`}>
      <header className="character-head">
        <h3>{character.name}</h3>
        <Badge value={character.status} />
        {current ? <Badge value="approved" text={`v${current.version} approved`} /> : <Badge value="pending" text="no approved version" />}
        <span className="muted">created by {character.created_by}, {timeAgo(character.created_at)}</span>
      </header>
      {pending ? (
        <Notice tone="info">
          Version {pending.version} waits for your review on the <Link to="/approvals">Approvals</Link> page.
        </Notice>
      ) : null}
      {current ? (
        <>
          <CharacterVersionView version={versionView(current, names)} />
          <Checks checks={current.checks} />
        </>
      ) : (
        <p className="muted">
          No approved version yet. Draw a pose sheet, approve its cut-outs in the{" "}
          <Link to={projectPath(character.design_project_id)}>design project</Link>, then ask Claude Code to write a
          version from them.
        </p>
      )}
      {message ? <Notice tone="success">{message}</Notice> : null}
      <Problem error={error} />
      <div className="actions">
        <Link to={projectPath(character.design_project_id)}>Design project (pose sheets)</Link>
        {character.status === "active" ? (
          <>
            <button type="button" onClick={() => setDrawing(!drawing)}>
              {drawing ? "Close" : "Draw poses"}
            </button>
            <button type="button" onClick={() => setStatus("retired")}>
              Retire
            </button>
          </>
        ) : (
          <button type="button" onClick={() => setStatus("active")}>
            Bring back
          </button>
        )}
      </div>
      {drawing ? (
        <PoseSheetForm
          character={character}
          onDone={(text) => {
            setMessage(text);
            setDrawing(false);
          }}
        />
      ) : null}
    </article>
  );
}

export function CharactersPage() {
  const channels = useResource((signal) => api.channels.list(false, { signal }), []);
  const characters = useResource((signal) => api.characters.list({}, { signal }), [], 10000);
  const names = new Map((characters.data ?? []).map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title="Characters"
        subtitle="Each channel's recurring cast. A character looks the same in every episode because its approved pictures are reused, not redrawn."
      />
      <Problem error={channels.error ?? characters.error} />
      {characters.data === undefined || channels.data === undefined ? (
        <Loading />
      ) : (
        <>
          {channels.data.map((channel) => {
            const cast = characters.data?.filter((c) => c.channel_id === channel.id) ?? [];
            if (cast.length === 0) return null;
            return (
              <Section key={channel.id} title={channel.name}>
                <div className="character-list">
                  {cast.map((character) => (
                    <CharacterCard key={character.id} character={character} names={names} onChanged={characters.reload} />
                  ))}
                </div>
              </Section>
            );
          })}
          {characters.data.length === 0 ? (
            <Empty>No characters yet. Ask Claude Code to design one, or create one below.</Empty>
          ) : null}
          {channels.data.length > 0 ? (
            <Section title="New character">
              <NewCharacterForm channels={channels.data} onCreated={characters.reload} />
            </Section>
          ) : null}
        </>
      )}
    </>
  );
}
