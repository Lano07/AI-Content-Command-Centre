/** YouTube: connecting channels (Channels page) and private uploads (project page). */

import { type FormEvent, useEffect, useState } from "react";
import { api } from "../api/endpoints";
import type {
  AssetOut,
  ChannelOut,
  ProjectDetailOut,
  UploadOut,
  YouTubeAccountOut,
  YouTubeStatusOut,
} from "../api/types.gen";
import { formatBytes, formatDateTime, label, timeAgo } from "../lib/format";
import { safeUrl } from "../lib/links";
import {
  activeUpload,
  byteLength,
  DESCRIPTION_MAX_BYTES,
  metadataProblems,
  parseTags,
  signInMessage,
  TAGS_MAX,
  tagsLength,
  TITLE_MAX,
  uploadBusy,
  uploadProgress,
  youtubeStateText,
} from "../lib/publishing";
import { Link } from "../lib/router";
import { useResource } from "../lib/useResource";
import { Badge, Empty, KeyValues, Loading, Notice, Problem, ProgressBar, Section } from "./ui";

const DEFAULT_CATEGORY = 24;

function NotConfigured() {
  return (
    <Notice tone="info">
      YouTube is not set up yet. Create your own free Google Cloud OAuth client (type "Desktop app"), put its ID
      and secret in <code>.env</code> as <code>ACCC_YOUTUBE_CLIENT_ID</code> and{" "}
      <code>ACCC_YOUTUBE_CLIENT_SECRET</code>, and restart the command centre. Step by step:{" "}
      <code>docs/youtube-setup.md</code>.
    </Notice>
  );
}

/** Read and forget the `?youtube=` outcome the sign-in left in the address. */
function useSignInOutcome(): string | null {
  const [outcome] = useState(() => new URLSearchParams(window.location.search).get("youtube"));
  useEffect(() => {
    if (outcome !== null) window.history.replaceState(null, "", window.location.pathname);
  }, [outcome]);
  return outcome;
}

function ConnectionRow({
  channel,
  account,
  configured,
  onChanged,
}: {
  channel: ChannelOut;
  account: YouTubeAccountOut | undefined;
  configured: boolean;
  onChanged: (error: unknown) => void;
}) {
  const [busy, setBusy] = useState(false);

  async function connect() {
    setBusy(true);
    try {
      const { authorization_url } = await api.youtube.signIn(channel.id);
      const href = safeUrl(authorization_url);
      if (href) window.location.assign(href); // Google's consent page, in this tab
      else throw new Error("the server returned an unexpected sign-in address");
    } catch (caught) {
      setBusy(false);
      onChanged(caught);
    }
  }

  async function disconnect() {
    setBusy(true);
    try {
      await api.youtube.disconnect(channel.id);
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
        <strong>{channel.name}</strong> <span className="muted">({label(channel.audience)})</span>
      </td>
      <td>
        {account ? (
          <>
            {account.youtube_title} {account.youtube_handle ? <span className="muted">{account.youtube_handle}</span> : null}
            <div className="muted id">{account.youtube_channel_id}</div>
          </>
        ) : (
          <span className="muted">Not connected</span>
        )}
      </td>
      <td>
        {account ? <Badge value={account.status} /> : null}
        {account?.status_message ? <div className="muted">{account.status_message}</div> : null}
        {account ? <div className="muted">connected {timeAgo(account.connected_at)}</div> : null}
      </td>
      <td className="row-actions">
        {!account || account.status === "reconnect_needed" ? (
          <button type="button" className="primary" disabled={busy || !configured || !!channel.archived_at}
            onClick={connect}>
            {account ? "Connect again" : "Connect YouTube"}
          </button>
        ) : null}
        {account ? (
          <button type="button" disabled={busy} onClick={disconnect}>
            Disconnect
          </button>
        ) : null}
      </td>
    </tr>
  );
}

/** Channels page: which YouTube channel each channel uploads to. Connecting is yours alone. */
export function YouTubeConnections({ channels }: { channels: ChannelOut[] }) {
  const status = useResource((signal) => api.youtube.status({ signal }), []);
  const message = signInMessage(useSignInOutcome());
  const [error, setError] = useState<unknown>(null);

  function changed(caught: unknown) {
    setError(caught);
    status.reload();
  }

  return (
    <Section title="YouTube">
      {message ? <Notice tone={message.tone}>{message.text}</Notice> : null}
      <p className="hint">
        Uploads are always private: nobody else sees a video until you make it public yourself in YouTube Studio.
        The sign-in is kept in your computer's credential store, never in the database or <code>.env</code>.
      </p>
      <Problem error={status.error ?? error} />
      {status.data === undefined ? (
        <Loading />
      ) : (
        <>
          {status.data.configured ? null : <NotConfigured />}
          {channels.length === 0 ? (
            <Empty>Create a channel first.</Empty>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Channel</th>
                    <th scope="col">YouTube channel</th>
                    <th scope="col">State</th>
                    <th scope="col"><span className="visually-hidden">Actions</span></th>
                  </tr>
                </thead>
                <tbody>
                  {channels.map((channel) => (
                    <ConnectionRow
                      key={channel.id}
                      channel={channel}
                      account={status.data?.accounts.find((a) => a.channel_id === channel.id)}
                      configured={status.data?.configured ?? false}
                      onChanged={changed}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </Section>
  );
}

function UploadCard({ upload, onChanged }: { upload: UploadOut; onChanged: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const studio = safeUrl(upload.studio_url);

  async function act(action: (id: string) => Promise<UploadOut>) {
    setBusy(true);
    setError(null);
    try {
      await action(upload.id);
      onChanged();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="upload-card" aria-label={`Upload: ${upload.title}`}>
      <header className="upload-head">
        <strong>{upload.title}</strong> <Badge value={upload.status} />
      </header>
      {upload.status === "awaiting_approval" ? (
        <Notice tone="info">
          Waiting for your approval on the <Link to="/approvals">Approvals</Link> page.
        </Notice>
      ) : null}
      {upload.status === "uploading" ? (
        <div>
          <ProgressBar value={uploadProgress(upload)} label="Upload progress" />
          <span className="muted">
            {formatBytes(upload.bytes_sent)} of {formatBytes(upload.size_bytes)}
          </span>
        </div>
      ) : null}
      {upload.status === "queued" ? (
        <p className="muted">
          {upload.next_attempt_at ? `Next try ${formatDateTime(upload.next_attempt_at)}.` : "Starts in a moment."}
        </p>
      ) : null}
      {upload.error_message ? (
        <Notice tone={upload.status === "failed" || upload.error_code === "not_private" ? "warning" : "info"}>
          {upload.error_message}
        </Notice>
      ) : null}
      {upload.status === "uploaded" ? (
        <p>
          {youtubeStateText(upload)}{" "}
          {studio ? (
            <a href={studio} target="_blank" rel="noreferrer noopener">
              Open in YouTube Studio
            </a>
          ) : null}
          <span className="muted"> - make it public there when you are ready.</span>
        </p>
      ) : null}
      <KeyValues
        items={[
          ["Goes to", upload.youtube_title || upload.youtube_channel_id],
          ["Privacy", "Private"],
          ["Made for kids", upload.made_for_kids ? "Yes (the channel's audience)" : "No (the channel's audience)"],
          ["AI label", upload.synthetic_media ? "Yes: altered or synthetic content" : "No"],
          ["Tags", upload.tags.join(", ") || "-"],
          ["Description", <div className="pre-wrap">{upload.description || "-"}</div>],
          ["Prepared by", `${upload.created_by}, ${timeAgo(upload.created_at)}`],
        ]}
      />
      <Problem error={error} />
      <div className="actions">
        {upload.status === "failed" ? (
          <button type="button" className="primary" disabled={busy} onClick={() => act(api.uploads.retry)}>
            Retry
          </button>
        ) : null}
        {["awaiting_approval", "queued", "failed"].includes(upload.status) ? (
          <button type="button" disabled={busy} onClick={() => act(api.uploads.cancel)}>
            Cancel upload
          </button>
        ) : null}
        {upload.status === "uploaded" && upload.youtube_video_id ? (
          <button type="button" disabled={busy} onClick={() => act(api.uploads.check)}>
            Check on YouTube
          </button>
        ) : null}
      </div>
    </article>
  );
}

function UploadForm({
  project,
  video,
  youtube,
  account,
  onPrepared,
}: {
  project: ProjectDetailOut;
  video: AssetOut;
  youtube: YouTubeStatusOut;
  account: YouTubeAccountOut;
  onPrepared: () => void;
}) {
  const approvedScript = project.scripts.find((s) => s.status === "approved");
  const [title, setTitle] = useState((approvedScript?.title ?? project.title).slice(0, TITLE_MAX));
  const [description, setDescription] = useState("");
  const [tagText, setTagText] = useState("");
  const [category, setCategory] = useState(DEFAULT_CATEGORY);
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const tags = parseTags(tagText);
  const problems = metadataProblems(title, description, tags);
  const prefix = `upload-${video.id}`;

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.uploads.prepare({ asset_id: video.id, title: title.trim(), description, tags, category_id: category });
      onPrepared();
    } catch (caught) {
      setError(caught);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} aria-label={`Upload ${video.filename} to YouTube`}>
      <div className="form-grid">
        <div className="field field-wide">
          <label htmlFor={`${prefix}-title`}>Title</label>
          <input id={`${prefix}-title`} required maxLength={TITLE_MAX} value={title}
            onChange={(e) => setTitle(e.target.value)} />
          <small className="hint">{title.length}/{TITLE_MAX} characters</small>
        </div>
        <div className="field field-wide">
          <label htmlFor={`${prefix}-description`}>Description</label>
          <textarea id={`${prefix}-description`} rows={4} value={description}
            onChange={(e) => setDescription(e.target.value)} />
          <small className="hint">
            {byteLength(description)}/{DESCRIPTION_MAX_BYTES} bytes. Credit lines the music's licence asks for are
            added automatically.
          </small>
        </div>
        <div className="field">
          <label htmlFor={`${prefix}-tags`}>Tags</label>
          <input id={`${prefix}-tags`} value={tagText} placeholder="octopus, ocean facts"
            onChange={(e) => setTagText(e.target.value)} />
          <small className="hint">Separated by commas. {tagsLength(tags)}/{TAGS_MAX} characters</small>
        </div>
        <div className="field">
          <label htmlFor={`${prefix}-category`}>Category</label>
          <select id={`${prefix}-category`} value={category} onChange={(e) => setCategory(Number(e.target.value))}>
            {youtube.categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      <KeyValues
        items={[
          ["Goes to", `${account.youtube_title} (${account.youtube_channel_id})`],
          ["Privacy", "Private: you make it public yourself in YouTube Studio"],
          ["Made for kids", project.channel.audience === "made_for_kids" ? "Yes (the channel's audience)" : "No (the channel's audience)"],
          ["AI label", "As decided in the video's editorial checklist"],
        ]}
      />
      {problems.length > 0 && title ? (
        <ul className="checks">
          {problems.map((problem) => (
            <li key={problem} className="check check-warning">{problem}</li>
          ))}
        </ul>
      ) : null}
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || problems.length > 0}>
          Prepare private upload
        </button>
        <span className="muted">You approve it on the Approvals page before anything is sent.</span>
      </div>
    </form>
  );
}

/** Project page: approved videos, their uploads, and a form to prepare one. */
export function UploadsSection({ project }: { project: ProjectDetailOut }) {
  const videos = project.assets.filter((a) => a.kind === "video" && a.status === "approved");
  const [busy, setBusy] = useState(false);
  const uploads = useResource(
    (signal) => api.uploads.list({ project_id: project.id }, { signal }),
    [project.id],
    busy ? 2000 : 15000,
  );
  const youtube = useResource((signal) => api.youtube.status({ signal }), []);
  const list = uploads.data ?? [];
  const nowBusy = list.some(uploadBusy);
  useEffect(() => setBusy(nowBusy), [nowBusy]);

  if (videos.length === 0 && list.length === 0) return null;
  const account = youtube.data?.accounts.find((a) => a.channel_id === project.channel_id);

  return (
    <Section title="YouTube">
      <Problem error={uploads.error ?? youtube.error} />
      {youtube.data === undefined || uploads.data === undefined ? (
        <Loading />
      ) : (
        <>
          {!youtube.data.configured ? <NotConfigured /> : null}
          {youtube.data.configured && !account ? (
            <Notice tone="info">
              Connect {project.channel.name} to YouTube on the <Link to="/channels">Channels</Link> page to upload
              its videos.
            </Notice>
          ) : null}
          {account?.status === "reconnect_needed" ? (
            <Notice tone="warning">
              The YouTube connection needs renewing: connect again on the <Link to="/channels">Channels</Link> page.
            </Notice>
          ) : null}
          {videos.map((video) => {
            const mine = list.filter((u) => u.asset_id === video.id);
            const open = activeUpload(list, video.id);
            return (
              <div key={video.id} className="upload-video">
                <h3>
                  {video.filename} <span className="muted">approved {timeAgo(video.decided_at)}</span>
                </h3>
                {mine.map((upload) => (
                  <UploadCard key={upload.id} upload={upload} onChanged={uploads.reload} />
                ))}
                {!open && account?.status === "connected" && youtube.data ? (
                  <UploadForm project={project} video={video} youtube={youtube.data} account={account}
                    onPrepared={uploads.reload} />
                ) : null}
              </div>
            );
          })}
        </>
      )}
    </Section>
  );
}
