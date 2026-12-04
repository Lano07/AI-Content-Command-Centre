import { useState } from "react";
import { api } from "../api/endpoints";
import type { JobStatus } from "../api/types.gen";
import { JobTable } from "../components/JobTable";
import { Loading, PageHeader, Problem, Section } from "../components/ui";
import { useResource } from "../lib/useResource";

const FILTERS: { label: string; statuses: JobStatus[] }[] = [
  {
    label: "Active",
    statuses: ["awaiting_approval", "queued", "waiting_for_provider", "claimed", "running", "uploading_result"],
  },
  { label: "Waiting for approval", statuses: ["awaiting_approval"] },
  { label: "Running", statuses: ["claimed", "running", "uploading_result"] },
  { label: "Completed", statuses: ["completed"] },
  { label: "Failed", statuses: ["failed"] },
  { label: "Blocked", statuses: ["blocked_by_policy", "waiting_for_provider"] },
  { label: "Cancelled", statuses: ["cancelled"] },
  { label: "All", statuses: [] },
];

export function JobsPage() {
  const [selected, setSelected] = useState(0);
  const filter = FILTERS[selected] ?? FILTERS[0]!;
  const jobs = useResource(
    (signal) => api.jobs.list({ status: filter.statuses, limit: 200 }, { signal }),
    [selected],
    3000,
  );
  return (
    <>
      <PageHeader
        title="Jobs"
        subtitle="Generation work and where it is. Workers pick up queued jobs on their own."
      />
      <div className="filters" role="group" aria-label="Filter jobs by status">
        {FILTERS.map((option, index) => (
          <button
            key={option.label}
            type="button"
            className={index === selected ? "chip selected" : "chip"}
            aria-pressed={index === selected}
            onClick={() => setSelected(index)}
          >
            {option.label}
          </button>
        ))}
      </div>
      <Section title={filter.label}>
        <Problem error={jobs.error} />
        {jobs.data ? <JobTable jobs={jobs.data} empty="No jobs with this status." /> : <Loading />}
      </Section>
    </>
  );
}
