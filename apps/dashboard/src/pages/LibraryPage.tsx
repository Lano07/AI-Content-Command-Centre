/** Creative library: music you collected, each track with its licence record (ADR-027). */

import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { CommercialUse, LibraryItemOut } from "../api/types.gen";
import { Badge, Empty, Loading, Notice, PageHeader, Problem, Section } from "../components/ui";
import { formatBytes, formatDateTime } from "../lib/format";
import { safeUrl } from "../lib/links";
import { useResource } from "../lib/useResource";

const USES: { value: CommercialUse; text: string }[] = [
  { value: "allowed", text: "Allowed (commercial use permitted)" },
  { value: "non_commercial", text: "Non-commercial only" },
  { value: "conditional", text: "Conditional (thresholds or conditions)" },
  { value: "unknown", text: "Not sure yet" },
];

/** The media type the server expects, from the file's own type or its extension. */
export function musicType(file: File): string | null {
  const name = file.name.toLowerCase();
  if (file.type === "audio/mpeg" || name.endsWith(".mp3")) return "audio/mpeg";
  if (["audio/wav", "audio/x-wav", "audio/wave"].includes(file.type) || name.endsWith(".wav")) return "audio/wav";
  return null;
}

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

function AddTrackForm({ onAdded }: { onAdded: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [licence, setLicence] = useState("");
  const [use, setUse] = useState<CommercialUse>("allowed");
  const [sourceUrl, setSourceUrl] = useState("");
  const [author, setAuthor] = useState("");
  const [attribution, setAttribution] = useState("");
  const [verifiedOn, setVerifiedOn] = useState(today());
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const mediaType = file ? musicType(file) : null;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || !mediaType) return;
    setBusy(true);
    setError(null);
    try {
      await api.library.add(file, mediaType, {
        title: title.trim(),
        licence: licence.trim(),
        commercial_use: use,
        source_url: sourceUrl.trim(),
        author: author.trim(),
        attribution: attribution.trim(),
        verified_on: verifiedOn || null,
        notes: notes.trim(),
      });
      setFile(null);
      setTitle("");
      setLicence("");
      setSourceUrl("");
      setAuthor("");
      setAttribution("");
      setNotes("");
      (event.target as HTMLFormElement).reset();
      onAdded();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit}>
      <div className="form-grid">
        <div className="field field-wide">
          <label htmlFor="track-file">Music file (MP3 or WAV, up to 50 MB)</label>
          <input id="track-file" type="file" accept=".mp3,.wav,audio/mpeg,audio/wav" required
            onChange={(e) => {
              const chosen = e.target.files?.[0] ?? null;
              setFile(chosen);
              if (chosen && !title) setTitle(chosen.name.replace(/\.[^.]+$/, ""));
            }} />
          {file && !mediaType ? <small className="hint">Only MP3 and WAV files can be added.</small> : null}
        </div>
        <div className="field">
          <label htmlFor="track-title">Title</label>
          <input id="track-title" required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="track-author">Author</label>
          <input id="track-author" maxLength={200} value={author} onChange={(e) => setAuthor(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="track-licence">Licence</label>
          <input id="track-licence" required maxLength={120} value={licence} placeholder="For example CC BY 4.0"
            onChange={(e) => setLicence(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="track-use">Commercial use</label>
          <select id="track-use" value={use} onChange={(e) => setUse(e.target.value as CommercialUse)}>
            {USES.map((u) => (
              <option key={u.value} value={u.value}>
                {u.text}
              </option>
            ))}
          </select>
          <small className="hint">Monetised channels accept only "allowed" with a check date.</small>
        </div>
        <div className="field field-wide">
          <label htmlFor="track-source">Where it came from (web address)</label>
          <input id="track-source" type="url" required maxLength={2000} value={sourceUrl}
            placeholder="https://..." onChange={(e) => setSourceUrl(e.target.value)} />
        </div>
        <div className="field field-wide">
          <label htmlFor="track-attribution">Credit line the licence asks for</label>
          <input id="track-attribution" maxLength={1000} value={attribution}
            placeholder="For example: Music: Calm Piano by Example (CC BY 4.0)"
            onChange={(e) => setAttribution(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="track-verified">Licence checked on</label>
          <input id="track-verified" type="date" max={today()} value={verifiedOn}
            onChange={(e) => setVerifiedOn(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="track-notes">Notes</label>
          <input id="track-notes" maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary"
          disabled={busy || !file || !mediaType || !title.trim() || !licence.trim() || !sourceUrl.trim()}>
          {busy ? "Adding..." : "Add to the library"}
        </button>
      </div>
    </form>
  );
}

function TrackCard({ item, onChanged }: { item: LibraryItemOut; onChanged: () => void }) {
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const href = safeUrl(item.source_url);

  async function setStatus(status: LibraryItemOut["status"]) {
    setBusy(true);
    setError(null);
    try {
      await api.library.update(item.id, { status });
      onChanged();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="card track" aria-labelledby={`track-${item.id}`}>
      <div className="card-header">
        <div>
          <h3 id={`track-${item.id}`}>{item.title}</h3>
          <p className="muted">
            {item.author || "Unknown author"} · {item.licence} · {formatBytes(item.size_bytes)}
          </p>
        </div>
        <div className="badges">
          <Badge value={item.commercial_use} />
          <Badge value={item.status} />
        </div>
      </div>
      <audio controls preload="none" src={item.content_url} aria-label={`Play ${item.title}`} />
      <dl className="key-values">
        <div>
          <dt>Source</dt>
          <dd>{href ? <a href={href} target="_blank" rel="noreferrer noopener">{item.source_url}</a> : item.source_url}</dd>
        </div>
        <div>
          <dt>Credit line</dt>
          <dd>{item.attribution || "-"}</dd>
        </div>
        <div>
          <dt>Licence checked</dt>
          <dd>{item.verified_on ?? "never"}</dd>
        </div>
        <div>
          <dt>Added</dt>
          <dd>{formatDateTime(item.created_at)}</dd>
        </div>
      </dl>
      {item.notes ? <p className="muted">{item.notes}</p> : null}
      <Problem error={error} />
      <div className="actions">
        {item.status === "active" ? (
          <button type="button" disabled={busy} onClick={() => setStatus("retired")}>
            Retire (keep the record, stop offering it)
          </button>
        ) : (
          <button type="button" disabled={busy} onClick={() => setStatus("active")}>
            Offer it again
          </button>
        )}
      </div>
    </article>
  );
}

export function LibraryPage() {
  const items = useResource((signal) => api.library.list({}, { signal }), []);
  return (
    <>
      <PageHeader
        title="Library"
        subtitle="Music for your videos, each track with the licence it came with. Claude Code can choose from it; only you add tracks."
      />
      <Notice>
        Record exactly what the source's terms say. Tracks whose commercial use is not allowed are refused on
        monetised channels, and "not sure yet" is refused everywhere until you update it.
      </Notice>
      <Section title="Add a track">
        <AddTrackForm onAdded={items.reload} />
      </Section>
      <Section title={`Tracks (${items.data?.length ?? 0})`}>
        <Problem error={items.error} />
        {items.data ? (
          items.data.length === 0 ? (
            <Empty>No music yet.</Empty>
          ) : (
            <div className="track-list">
              {items.data.map((item) => (
                <TrackCard key={item.id} item={item} onChanged={items.reload} />
              ))}
            </div>
          )
        ) : (
          !items.error && <Loading />
        )}
      </Section>
    </>
  );
}
