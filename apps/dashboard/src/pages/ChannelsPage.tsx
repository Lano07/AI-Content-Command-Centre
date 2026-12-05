import { type FormEvent, useEffect, useState } from "react";
import { api } from "../api/endpoints";
import type { Audience, ChannelKind, ChannelOut, ChannelUpdate } from "../api/types.gen";
import { YouTubeConnections } from "../components/Publishing";
import { Badge, Empty, Loading, PageHeader, Problem, Section } from "../components/ui";
import { label } from "../lib/format";
import { useResource } from "../lib/useResource";

const KINDS: ChannelKind[] = ["entertainment", "kids", "clips", "other"];
const AUDIENCES: Audience[] = ["general", "made_for_kids"];

function NewChannelForm({ onCreated }: { onCreated: () => void }) {
  const [name, setName] = useState("");
  const [kind, setKind] = useState<ChannelKind>("entertainment");
  const [audience, setAudience] = useState<Audience>("general");
  const [monetised, setMonetised] = useState(false);
  const [language, setLanguage] = useState("en");
  const [description, setDescription] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.channels.create({ name: name.trim(), kind, audience, monetised, language, description });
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
    <form onSubmit={submit}>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="channel-name">Name</label>
          <input id="channel-name" required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="channel-kind">Kind</label>
          <select id="channel-kind" value={kind} onChange={(e) => setKind(e.target.value as ChannelKind)}>
            {KINDS.map((k) => (
              <option key={k} value={k}>{label(k)}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="channel-audience">Audience</label>
          <select id="channel-audience" value={audience}
            onChange={(e) => setAudience(e.target.value as Audience)}>
            {AUDIENCES.map((a) => (
              <option key={a} value={a}>{label(a)}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="channel-language">Language</label>
          <input id="channel-language" required pattern="[a-z]{2,3}(-[A-Z]{2})?" value={language}
            onChange={(e) => setLanguage(e.target.value)} />
          <small className="hint">For example en or en-GB.</small>
        </div>
        <div className="field field-boolean">
          <label htmlFor="channel-monetised">Monetised</label>
          <input id="channel-monetised" type="checkbox" checked={monetised}
            onChange={(e) => setMonetised(e.target.checked)} />
          <small className="hint">Monetised channels refuse models whose licence forbids commercial use.</small>
        </div>
        <div className="field field-wide">
          <label htmlFor="channel-description">Description</label>
          <textarea id="channel-description" rows={2} maxLength={2000} value={description}
            onChange={(e) => setDescription(e.target.value)} />
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !name.trim()}>
          Create channel
        </button>
      </div>
    </form>
  );
}

function ChannelRow({ channel, onChanged }: { channel: ChannelOut; onChanged: (error: unknown) => void }) {
  const [busy, setBusy] = useState(false);
  async function update(body: ChannelUpdate) {
    setBusy(true);
    try {
      await api.channels.update(channel.id, body);
      onChanged(null);
    } catch (caught) {
      onChanged(caught);
    } finally {
      setBusy(false);
    }
  }
  return (
    <tr>
      <td>
        <strong>{channel.name}</strong> <span className="muted id">{channel.slug}</span>
        {channel.description ? <div className="muted">{channel.description}</div> : null}
      </td>
      <td>{label(channel.kind)}</td>
      <td>{label(channel.audience)}</td>
      <td>{channel.language}</td>
      <td>{channel.monetised ? <Badge value="conditional" text="monetised" /> : "No"}</td>
      <td>{channel.archived_at ? <Badge value="archived" /> : <Badge value="available" text="active" />}</td>
      <td className="row-actions">
        <button type="button" disabled={busy} onClick={() => update({ monetised: !channel.monetised })}>
          {channel.monetised ? "Mark not monetised" : "Mark monetised"}
        </button>
        <button type="button" disabled={busy} onClick={() => update({ archived: !channel.archived_at })}>
          {channel.archived_at ? "Restore" : "Archive"}
        </button>
      </td>
    </tr>
  );
}

/** Parse the profile text: a JSON object, or a problem to show. */
export function parseProfile(text: string): { profile?: Record<string, unknown>; problem?: string } {
  let value: unknown;
  try {
    value = JSON.parse(text.trim() || "{}");
  } catch (error) {
    return { problem: `Not valid JSON: ${(error as Error).message}` };
  }
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return { problem: "The profile must be a JSON object: { ... }" };
  }
  return { profile: value as Record<string, unknown> };
}

function ProfileEditor({ channels, onSaved }: { channels: ChannelOut[]; onSaved: () => void }) {
  const [channelId, setChannelId] = useState(channels[0]?.id ?? "");
  const [text, setText] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);
  const parsed = parseProfile(text);

  // Load the chosen channel's profile when the choice changes (not on every refresh).
  useEffect(() => {
    const channel = channels.find((c) => c.id === channelId);
    setText(JSON.stringify(channel?.profile ?? {}, null, 2));
    setSaved(false);
  }, [channelId]);

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!parsed.profile) return;
    setBusy(true);
    setError(null);
    try {
      await api.channels.update(channelId, { profile: parsed.profile });
      setSaved(true);
      onSaved();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save}>
      <p className="hint">
        The style guide the production pipeline reads: tone, target length, voice, image source and style, music
        level, topics to avoid. See channels/entertainment/README.md for the fields.
      </p>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="profile-channel">Channel</label>
          <select id="profile-channel" value={channelId} onChange={(e) => setChannelId(e.target.value)}>
            {channels.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field field-wide">
          <label htmlFor="profile-json">Profile (JSON)</label>
          <textarea id="profile-json" rows={12} className="code" spellCheck={false} value={text}
            onChange={(e) => {
              setText(e.target.value);
              setSaved(false);
            }} />
          {parsed.problem ? <small className="hint">{parsed.problem}</small> : null}
        </div>
      </div>
      <Problem error={error} />
      {saved ? <p className="notice success">Profile saved.</p> : null}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !parsed.profile || !channelId}>
          Save profile
        </button>
      </div>
    </form>
  );
}

export function ChannelsPage() {
  const [showArchived, setShowArchived] = useState(false);
  const channels = useResource((signal) => api.channels.list(showArchived, { signal }), [showArchived]);
  const [rowError, setRowError] = useState<unknown>(null);

  function changed(error: unknown) {
    setRowError(error);
    channels.reload();
  }

  return (
    <>
      <PageHeader
        title="Channels"
        subtitle="Each channel has its own audience and licence rules. Only you can create or change channels."
        actions={
          <label className="inline">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            Show archived
          </label>
        }
      />
      <Problem error={channels.error ?? rowError} />
      <Section title="Channels">
        {channels.data === undefined ? (
          <Loading />
        ) : channels.data.length === 0 ? (
          <Empty>No channels yet.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Channel</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Audience</th>
                  <th scope="col">Language</th>
                  <th scope="col">Monetised</th>
                  <th scope="col">State</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {channels.data.map((channel) => (
                  <ChannelRow key={channel.id} channel={channel} onChanged={changed} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      {channels.data ? <YouTubeConnections channels={channels.data.filter((c) => !c.archived_at)} /> : null}
      <Section title="New channel">
        <NewChannelForm onCreated={channels.reload} />
      </Section>
      {channels.data && channels.data.length > 0 ? (
        <Section title="Channel profile">
          <ProfileEditor channels={channels.data} onSaved={channels.reload} />
        </Section>
      ) : null}
    </>
  );
}
