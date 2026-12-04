import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { ChannelOut, ProjectFormat } from "../api/types.gen";
import { Badge, Empty, Loading, PageHeader, Problem, Section } from "../components/ui";
import { label, shortId, timeAgo } from "../lib/format";
import { Link, navigate } from "../lib/router";
import { projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

const FORMATS: ProjectFormat[] = ["short", "episode", "clip", "other"];

function NewProjectForm({ channels }: { channels: ChannelOut[] }) {
  const active = channels.filter((c) => !c.archived_at);
  const [channelId, setChannelId] = useState("");
  const [title, setTitle] = useState("");
  const [format, setFormat] = useState<ProjectFormat>("short");
  const [brief, setBrief] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const chosen = channelId || active[0]?.id || "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const project = await api.projects.create({ channel_id: chosen, title, format, brief });
      navigate(projectPath(project.id));
    } catch (caught) {
      setError(caught);
      setBusy(false);
    }
  }

  if (active.length === 0) {
    return (
      <Empty>
        Create a <Link to="/channels">channel</Link> first: every project belongs to one.
      </Empty>
    );
  }
  return (
    <form onSubmit={submit}>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="project-channel">Channel</label>
          <select id="project-channel" value={chosen} onChange={(e) => setChannelId(e.target.value)}>
            {active.map((channel) => (
              <option key={channel.id} value={channel.id}>
                {channel.name}
                {channel.monetised ? " (monetised)" : ""}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="project-title">Title</label>
          <input id="project-title" required maxLength={200} value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="project-format">Format</label>
          <select id="project-format" value={format}
            onChange={(e) => setFormat(e.target.value as ProjectFormat)}>
            {FORMATS.map((f) => (
              <option key={f} value={f}>
                {label(f)}
              </option>
            ))}
          </select>
        </div>
        <div className="field field-wide">
          <label htmlFor="project-brief">Brief</label>
          <textarea id="project-brief" rows={3} maxLength={10000} value={brief}
            onChange={(e) => setBrief(e.target.value)} />
          <small className="hint">What the video is about; agents read this when they plan jobs.</small>
        </div>
      </div>
      <Problem error={error} />
      <div className="actions">
        <button type="submit" className="primary" disabled={busy || !title.trim()}>
          Create project
        </button>
      </div>
    </form>
  );
}

export function ProjectsPage() {
  const [showArchived, setShowArchived] = useState(false);
  const projects = useResource(
    (signal) => api.projects.list({ include_archived: showArchived }, { signal }),
    [showArchived],
    10000,
  );
  const channels = useResource((signal) => api.channels.list(false, { signal }), []);
  const channelName = new Map((channels.data ?? []).map((c) => [c.id, c.name]));

  return (
    <>
      <PageHeader
        title="Projects"
        subtitle="A project is one video (or clip) for one channel. Jobs and files belong to a project."
        actions={
          <label className="inline">
            <input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} />
            Show archived
          </label>
        }
      />
      <Problem error={projects.error ?? channels.error} />
      <Section title="All projects">
        {projects.data === undefined ? (
          <Loading />
        ) : projects.data.length === 0 ? (
          <Empty>No projects yet.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Project</th>
                  <th scope="col">Channel</th>
                  <th scope="col">Format</th>
                  <th scope="col">Status</th>
                  <th scope="col">Created by</th>
                  <th scope="col">Updated</th>
                </tr>
              </thead>
              <tbody>
                {projects.data.map((project) => (
                  <tr key={project.id}>
                    <td>
                      <Link to={projectPath(project.id)}>{project.title}</Link>
                      <span className="muted id"> {shortId(project.id)}</span>
                      {project.archived_at ? <> <Badge value="archived" /></> : null}
                    </td>
                    <td>{channelName.get(project.channel_id) ?? project.channel_id}</td>
                    <td>{label(project.format)}</td>
                    <td><Badge value={project.status} /></td>
                    <td>{project.created_by}</td>
                    <td title={project.updated_at}>{timeAgo(project.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>
      <Section title="New project">
        {channels.data === undefined ? <Loading /> : <NewProjectForm channels={channels.data} />}
      </Section>
    </>
  );
}
