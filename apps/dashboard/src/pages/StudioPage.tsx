/** AI Studio: the inbox of things to make (ADR-024). Claude Code picks up open requests. */

import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { ChannelOut, RequestOut } from "../api/types.gen";
import { Badge, Empty, Loading, Notice, PageHeader, Problem, Section } from "../components/ui";
import { formatDateTime, timeAgo } from "../lib/format";
import { Link } from "../lib/router";
import { projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

function NewRequestForm({ channels, onCreated }: { channels: ChannelOut[]; onCreated: () => void }) {
  const [channelId, setChannelId] = useState(channels[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [brief, setBrief] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.requests.create({ channel_id: channelId, title: title.trim(), brief: brief.trim() });
      setTitle("");
      setBrief("");
      onCreated();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  if (channels.length === 0) {
    return (
      <Empty>
        Create a channel first (<Link to="/channels">Channels</Link>): every request belongs to one.
      </Empty>
    );
  }
  return (
    <form onSubmit={submit}>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="request-channel">Channel</label>
          <select id="request-channel" value={channelId} onChange={(e) => setChannelId(e.target.value)}>
            {channels.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="request-title">What should we make?</label>
          <input id="request-title" required maxLength={200} value={title}
            placeholder="Why foxes dive head first into snow" onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field field-wide">
          <label htmlFor="request-brief">Brief</label>
          <textarea id="request-brief" rows={4} maxLength={10000} value={brief}
            placeholder="The angle, the audience, the tone, anything to include or avoid."
            onChange={(e) => setBrief(e.target.value)} />
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !title.trim() || !channelId}>
          Add request
        </button>
      </div>
    </form>
  );
}

function PitchActions({ item, onChanged }: { item: RequestOut; onChanged: () => void }) {
  const [note, setNote] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  async function decide(decision: "accept" | "decline") {
    setBusy(true);
    setError(null);
    try {
      await api.requests.decide(item.id, { decision, note });
      onChanged();
    } catch (caught) {
      setError(caught);
      setBusy(false);
    }
  }

  return (
    <div className="decision">
      <label htmlFor={`pitch-note-${item.id}`}>Note (optional)</label>
      <input id={`pitch-note-${item.id}`} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
      <Problem error={error} />
      <div className="actions">
        <button type="button" className="primary" disabled={busy} onClick={() => decide("accept")}>
          Accept
        </button>
        <button type="button" className="danger" disabled={busy} onClick={() => decide("decline")}>
          Decline
        </button>
      </div>
    </div>
  );
}

function RequestCard({
  item,
  channels,
  onChanged,
}: {
  item: RequestOut;
  channels: Map<string, string>;
  onChanged: () => void;
}) {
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
      setBusy(false);
    }
  }

  return (
    <article className="card request" aria-labelledby={`request-${item.id}`}>
      <div className="card-header">
        <div>
          <p className="eyebrow">
            {item.kind === "pitch" ? "Pitch from Claude Code" : "Your request"} · {channels.get(item.channel_id) ?? item.channel_id}
          </p>
          <h3 id={`request-${item.id}`}>{item.title}</h3>
          <p className="muted">
            Added by {item.created_by}, <span title={formatDateTime(item.created_at)}>{timeAgo(item.created_at)}</span>
            {item.project_id ? (
              <>
                {" "}· <Link to={projectPath(item.project_id)}>open the project</Link>
              </>
            ) : null}
          </p>
        </div>
        <Badge value={item.status} />
      </div>
      {item.brief ? <p className="brief">{item.brief}</p> : null}
      {item.decision_note ? <p className="muted">Note: "{item.decision_note}"</p> : null}
      {item.status === "proposed" ? <PitchActions item={item} onChanged={onChanged} /> : null}
      {item.status === "open" ? (
        <>
          <Problem error={error} />
          <div className="actions">
            <button type="button" disabled={busy} onClick={() => act(() => api.requests.start(item.id))}>
              Start the project myself
            </button>
            <button type="button" className="danger" disabled={busy}
              onClick={() => act(() => api.requests.decide(item.id, { decision: "decline", note: "" }))}>
              Decline
            </button>
          </div>
        </>
      ) : null}
    </article>
  );
}

const GROUPS: { title: string; statuses: RequestOut["status"][]; empty: string }[] = [
  { title: "Pitches waiting for you", statuses: ["proposed"], empty: "No pitches waiting." },
  {
    title: "Open: waiting for Claude Code",
    statuses: ["open"],
    empty: "Nothing open. Add a request above.",
  },
  { title: "In production", statuses: ["in_progress"], empty: "Nothing in production." },
  { title: "Done and declined", statuses: ["done", "declined"], empty: "Nothing finished yet." },
];

export function StudioPage() {
  const requests = useResource((signal) => api.requests.list({}, { signal }), [], 10000);
  const channels = useResource((signal) => api.channels.list(false, { signal }), []);
  const names = new Map((channels.data ?? []).map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title="AI Studio"
        subtitle="Ask for a Short in plain words. Claude Code picks up open requests, writes the script and storyboard, and every step comes back to you for approval."
      />
      <Section title="New request">
        {channels.data ? (
          <NewRequestForm channels={channels.data} onCreated={requests.reload} />
        ) : (
          <Loading />
        )}
      </Section>
      <Notice>
        To start work, ask Claude Code in this folder: "work on the open studio requests". It can also pitch ideas
        ("pitch three ideas for my channel"); pitches wait here until you accept them.
      </Notice>
      <Problem error={requests.error ?? channels.error} />
      {requests.data
        ? GROUPS.map((group) => {
            const items = requests.data?.filter((r) => group.statuses.includes(r.status)) ?? [];
            return (
              <Section key={group.title} title={`${group.title} (${items.length})`}>
                {items.length === 0 ? (
                  <Empty>{group.empty}</Empty>
                ) : (
                  <div className="request-list">
                    {items.map((item) => (
                      <RequestCard key={item.id} item={item} channels={names} onChanged={requests.reload} />
                    ))}
                  </div>
                )}
              </Section>
            );
          })
        : !requests.error && <Loading />}
    </>
  );
}
