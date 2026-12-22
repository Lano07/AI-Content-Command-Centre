import { useState } from "react";
import { api } from "../api/endpoints";
import { AssetPreview } from "../components/AssetPreview";
import {
  Badge,
  KeyValues,
  Loading,
  Notice,
  PageHeader,
  Problem,
  ProgressBar,
  Reasons,
  Section,
} from "../components/ui";
import { byJob } from "../lib/assets";
import { formatDateTime, percent, shortId, timeAgo } from "../lib/format";
import { kaggleNote, measurements } from "../lib/jobs";
import { Link } from "../lib/router";
import { projectPath } from "../lib/routes";
import { useResource } from "../lib/useResource";

const TERMINAL = new Set(["completed", "cancelled", "blocked_by_policy"]);

export function JobDetailPage({ id }: { id: string }) {
  const [finished, setFinished] = useState(false);
  const job = useResource((signal) => api.jobs.get(id, { signal }), [id], finished ? undefined : 2000);
  const [reason, setReason] = useState("");
  const [actionError, setActionError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const data = job.data;
  const isFinished = data ? TERMINAL.has(data.status) || data.status === "failed" : false;
  if (isFinished !== finished) setFinished(isFinished);

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    setActionError(null);
    try {
      await action();
      job.reload();
    } catch (error) {
      setActionError(error);
    } finally {
      setBusy(false);
    }
  }

  if (!data) {
    return (
      <>
        <PageHeader title="Job" />
        {job.error ? <Problem error={job.error} /> : <Loading />}
      </>
    );
  }

  const canCancel = !TERMINAL.has(data.status);
  const onKaggle = kaggleNote(data);
  const measured = measurements(data.metrics);
  return (
    <>
      <PageHeader
        title={data.title}
        subtitle={
          <>
            <Badge value={data.status} /> <code>{data.id}</code>
          </>
        }
        actions={
          <>
            {data.status === "failed" ? (
              <button type="button" disabled={busy} onClick={() => act(() => api.jobs.retry(id))}>
                Retry
              </button>
            ) : null}
            {canCancel ? (
              <span className="inline">
                <label className="visually-hidden" htmlFor="cancel-reason">
                  Reason for cancelling
                </label>
                <input
                  id="cancel-reason"
                  placeholder="Reason (optional)"
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                />
                <button
                  type="button"
                  className="danger"
                  disabled={busy}
                  onClick={() => act(() => api.jobs.cancel(id, reason))}
                >
                  Cancel job
                </button>
              </span>
            ) : null}
          </>
        }
      />
      <Problem error={actionError} />
      <Problem error={job.error} />
      <Reasons reasons={data.policy_reasons} warnings={data.policy_warnings} />
      {onKaggle ? <Notice>{onKaggle}</Notice> : null}
      {data.error_message ? (
        <div className="notice danger">
          <p>
            <code>{data.error_code}</code> {data.error_message}
          </p>
        </div>
      ) : null}

      <Section title="Details">
        <KeyValues
          items={[
            [
              "Project",
              <>
                <Link to={projectPath(data.project_id)}>Open project</Link>{" "}
                <span className="muted id">{shortId(data.project_id)}</span>
              </>,
            ],
            ["Workflow", <code>{data.workflow_id}</code>],
            ["Provider", data.provider_id],
            ["Requested by", data.requested_by],
            ["Attempt", `${data.attempt} of ${data.max_attempts}`],
            ["Worker", data.worker_id ?? "-"],
            [
              "Progress",
              <span className="inline">
                <ProgressBar value={data.progress} /> {percent(data.progress)} {data.progress_message}
              </span>,
            ],
            ["Created", formatDateTime(data.created_at)],
            ["Started", formatDateTime(data.started_at)],
            ["Finished", formatDateTime(data.finished_at)],
            ["Cancel reason", data.cancel_reason],
          ]}
        />
      </Section>

      {data.assets.length > 0 ? (
        <Section title="Results">
          <div className="assets">
            {byJob(data.assets).map((asset) => (
              <AssetPreview key={asset.id} asset={asset} />
            ))}
          </div>
        </Section>
      ) : null}

      {measured.length > 0 ? (
        <Section title="Measurements">
          <KeyValues items={measured} />
        </Section>
      ) : null}

      <Section title="Parameters">
        <pre className="code-block">{JSON.stringify(data.parameters, null, 2)}</pre>
      </Section>

      <Section title="History">
        <div className="table-wrap">
          <table className="history">
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Change</th>
                <th scope="col">By</th>
                <th scope="col">Message</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((event) => (
                <tr key={event.id}>
                  <td className="nowrap muted" title={formatDateTime(event.at)}>
                    {timeAgo(event.at)}
                  </td>
                  <td className="nowrap">
                    {event.from_status ? (
                      <>
                        <Badge value={event.from_status} />
                        <span aria-hidden="true"> → </span>
                        <span className="visually-hidden"> to </span>
                      </>
                    ) : null}
                    <Badge value={event.to_status} />
                  </td>
                  <td className="muted">{event.actor}</td>
                  <td>{event.message}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      {data.log_tail ? (
        <Section title="Worker log (end)">
          <pre className="code-block">{data.log_tail}</pre>
        </Section>
      ) : null}
    </>
  );
}
