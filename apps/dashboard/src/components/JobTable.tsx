import type { JobOut } from "../api/types.gen";
import { percent, shortId, timeAgo } from "../lib/format";
import { Link } from "../lib/router";
import { jobPath } from "../lib/routes";
import { Badge, Empty, ProgressBar } from "./ui";

const RUNNING = new Set(["claimed", "running", "uploading_result"]);

export function JobTable({ jobs, empty = "No jobs yet." }: { jobs: JobOut[]; empty?: string }) {
  if (jobs.length === 0) return <Empty>{empty}</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th scope="col">Job</th>
            <th scope="col">Workflow</th>
            <th scope="col">Provider</th>
            <th scope="col">Status</th>
            <th scope="col">Progress</th>
            <th scope="col">Attempt</th>
            <th scope="col">Updated</th>
          </tr>
        </thead>
        <tbody>
          {jobs.map((job) => (
            <tr key={job.id}>
              <td>
                <Link to={jobPath(job.id)}>{job.title}</Link>
                <span className="muted id"> {shortId(job.id)}</span>
              </td>
              <td><code>{job.workflow_id}</code></td>
              <td>{job.provider_id}</td>
              <td><Badge value={job.status} /></td>
              <td>
                {RUNNING.has(job.status) ? (
                  <span className="inline">
                    <ProgressBar value={job.progress} /> {percent(job.progress)}
                  </span>
                ) : job.status === "completed" ? "100%" : "-"}
              </td>
              <td>{job.attempt}/{job.max_attempts}</td>
              <td title={job.updated_at}>{timeAgo(job.updated_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
