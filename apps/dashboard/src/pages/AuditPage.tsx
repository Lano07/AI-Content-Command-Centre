import { type FormEvent, useState } from "react";
import { api } from "../api/endpoints";
import type { AuditEventOut } from "../api/types.gen";
import { Empty, Loading, PageHeader, Problem, Section } from "../components/ui";
import { formatDateTime, timeAgo } from "../lib/format";
import { Link } from "../lib/router";
import { jobPath, projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

const PAGE = 100;

function Subject({ event }: { event: AuditEventOut }) {
  const text = `${event.subject_type} ${event.subject_id}`;
  if (event.subject_type === "job") return <Link to={jobPath(event.subject_id)}>{text}</Link>;
  if (event.subject_type === "project") return <Link to={projectPath(event.subject_id)}>{text}</Link>;
  return <>{text}</>;
}

function compact(details: Record<string, unknown>): string {
  const text = JSON.stringify(details);
  if (text === "{}") return "";
  return text.length > 160 ? `${text.slice(0, 160)}...` : text;
}

export function AuditPage() {
  const [subject, setSubject] = useState("");
  const [draft, setDraft] = useState("");
  const [older, setOlder] = useState<AuditEventOut[]>([]);
  const [exhausted, setExhausted] = useState(false);
  const [olderError, setOlderError] = useState<unknown>(null);
  const first = useResource(
    (signal) => api.audit({ subject_id: subject || undefined, limit: PAGE }, { signal }),
    [subject],
  );
  const rows = [...(first.data ?? []), ...older];
  const canLoadMore = !exhausted && (first.data?.length ?? 0) === PAGE;

  function reset() {
    setOlder([]);
    setExhausted(false);
    setOlderError(null);
  }

  function filter(event: FormEvent) {
    event.preventDefault();
    reset();
    setSubject(draft.trim());
  }

  async function loadOlder() {
    const last = rows.at(-1);
    if (!last) return;
    try {
      const page = await api.audit({ subject_id: subject || undefined, before_id: last.id, limit: PAGE });
      setOlder((previous) => [...previous, ...page]);
      if (page.length < PAGE) setExhausted(true);
    } catch (caught) {
      setOlderError(caught);
    }
  }

  return (
    <>
      <PageHeader
        title="Audit log"
        subtitle="Every sign-in, request, decision, provider switch and job change, newest first. Secrets are never logged."
        actions={
          <button type="button" onClick={() => { reset(); first.reload(); }}>
            Refresh
          </button>
        }
      />
      <form className="inline-form" onSubmit={filter}>
        <label htmlFor="audit-subject">Only this subject ID</label>
        <input id="audit-subject" placeholder="job_..., prj_..., mock" value={draft}
          onChange={(e) => setDraft(e.target.value)} />
        <button type="submit">Filter</button>
      </form>
      <Problem error={first.error ?? olderError} />
      <Section title={subject ? `Events for ${subject}` : "Events"}>
        {first.data === undefined ? (
          <Loading />
        ) : rows.length === 0 ? (
          <Empty>No events.</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Actor</th>
                  <th scope="col">Action</th>
                  <th scope="col">Subject</th>
                  <th scope="col">Details</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((event) => (
                  <tr key={event.id}>
                    <td title={formatDateTime(event.at)}>{timeAgo(event.at)}</td>
                    <td>{event.actor}</td>
                    <td><code>{event.action}</code></td>
                    <td><Subject event={event} /></td>
                    <td><code className="details">{compact(event.details)}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {canLoadMore ? (
          <div className="actions">
            <button type="button" onClick={loadOlder}>Load older</button>
          </div>
        ) : null}
      </Section>
    </>
  );
}
