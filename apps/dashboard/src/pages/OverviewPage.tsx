import { api } from "../api/endpoints";
import type { SystemStatusOut } from "../api/types.gen";
import { JobTable } from "../components/JobTable";
import { Loading, PageHeader, Problem, Section } from "../components/ui";
import { formatBytes, sentence } from "../lib/format";
import { Link } from "../lib/router";
import { type Resource, useResource } from "../lib/useResource";

function Stat({
  label,
  value,
  to,
  alert = false,
}: {
  label: string;
  value: number;
  to?: string;
  alert?: boolean;
}) {
  const content = (
    <>
      <span className="stat-value">{value}</span>
      <span className="stat-label">{label}</span>
    </>
  );
  const className = `stat${alert && value > 0 ? " stat-alert" : ""}`;
  return to ? (
    <Link to={to} className={className}>
      {content}
    </Link>
  ) : (
    <div className={className}>{content}</div>
  );
}

export function OverviewPage({ status }: { status: Resource<SystemStatusOut> }) {
  const jobs = useResource((signal) => api.jobs.list({ limit: 8 }, { signal }), [], 5000);
  const data = status.data;
  const count = (name: string) => data?.job_counts[name] ?? 0;
  const configurable = data
    ? Object.entries(data.approval_policy).filter(([, rule]) => !rule.locked)
    : [];
  const locked = data
    ? Object.entries(data.approval_policy).filter(([, rule]) => rule.locked)
    : [];

  return (
    <>
      <PageHeader
        title="Overview"
        subtitle="Nothing is generated, spent or published without your approval."
      />
      <Problem error={status.error} />
      {data ? (
        <div className="stats">
          <Stat label="Waiting for you" value={data.pending_approvals} to="/approvals" alert />
          <Stat label="Running" value={count("claimed") + count("running") + count("uploading_result")} to="/jobs" />
          <Stat label="Queued" value={count("queued")} to="/jobs" />
          <Stat label="Completed" value={count("completed")} />
          <Stat label="Failed or blocked" value={count("failed") + count("blocked_by_policy")} alert />
          <Stat label="Workers online" value={data.workers_online} to="/providers" />
        </div>
      ) : (
        <Loading />
      )}

      <Section title="Recent jobs" actions={<Link to="/jobs">All jobs</Link>}>
        <Problem error={jobs.error} />
        {jobs.data ? <JobTable jobs={jobs.data} /> : <Loading />}
      </Section>

      {data ? (
        <Section title="Safeguards">
          <ul className="plain-list">
            <li>
              <strong>Zero additional spend.</strong> Paid and unknown-cost providers can never be
              switched on; trial providers only through an approval.{" "}
              <Link to="/providers">{data.providers_enabled} provider(s) enabled</Link>.
            </li>
            {configurable.map(([action, rule]) => (
              <li key={action}>
                <strong>{sentence(action)}:</strong>{" "}
                {rule.required ? "needs your approval" : "approval switched off in approval-policy.toml"}
                .
              </li>
            ))}
            <li>
              <strong>Always need you:</strong> {locked.map(([action]) => sentence(action)).join(", ")}.
            </li>
            <li>
              <strong>Workers:</strong> leases last {String(data.limits.lease_seconds)} s, at most{" "}
              {String(data.limits.max_job_attempts)} attempts per job, uploads up to{" "}
              {formatBytes(Number(data.limits.max_upload_bytes))}.
            </li>
          </ul>
        </Section>
      ) : null}
    </>
  );
}
