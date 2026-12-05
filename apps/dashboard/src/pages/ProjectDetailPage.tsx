import { type FormEvent, useMemo, useState } from "react";
import { api } from "../api/endpoints";
import type { JobOut, ProjectDetailOut, ProviderOut, WorkflowOut } from "../api/types.gen";
import { AssetPreview } from "../components/AssetPreview";
import { InputPicker } from "../components/InputPicker";
import { JobTable } from "../components/JobTable";
import { ParameterForm } from "../components/ParameterForm";
import { PipelineSections } from "../components/Pipeline";
import { UploadsSection } from "../components/Publishing";
import {
  Badge,
  Empty,
  KeyValues,
  Loading,
  Notice,
  PageHeader,
  Problem,
  Reasons,
  Section,
} from "../components/ui";
import { byJob } from "../lib/assets";
import { formatDateTime, label, sentence, timeAgo } from "../lib/format";
import { buildInputs, initialSelection, type InputSelection } from "../lib/inputs";
import { Link } from "../lib/router";
import { jobPath } from "../lib/routes";
import { buildParameters, fieldsFromSchema, initialValues } from "../lib/schemaForm";
import { useResource } from "../lib/useResource";

function JobOutcome({ job }: { job: JobOut }) {
  if (job.status === "blocked_by_policy") {
    return <Reasons reasons={job.policy_reasons} warnings={job.policy_warnings} />;
  }
  return (
    <Notice tone="success">
      Job <Link to={jobPath(job.id)}>{job.title}</Link> created:{" "}
      {job.status === "awaiting_approval" ? (
        <>
          it waits for your approval on the <Link to="/approvals">Approvals</Link> page.
        </>
      ) : (
        <>{label(job.status)}.</>
      )}
    </Notice>
  );
}

function NewJobForm({
  project,
  workflows,
  providers,
  onCreated,
}: {
  project: ProjectDetailOut;
  workflows: WorkflowOut[];
  providers: ProviderOut[];
  onCreated: () => void;
}) {
  // Steps that make material (images, narration) first; steps that combine it (render) after.
  const active = workflows
    .filter((w) => w.status === "active")
    .sort((a, b) => Number(a.inputs.length > 0) - Number(b.inputs.length > 0) || a.name.localeCompare(b.name));
  const [workflowId, setWorkflowId] = useState(active[0]?.id ?? "");
  const workflow = active.find((w) => w.id === workflowId) ?? active[0];
  const fields = useMemo(() => fieldsFromSchema(workflow?.parameters_schema), [workflow]);
  const [values, setValues] = useState<Record<string, string>>(() => initialValues(fields));
  const [selection, setSelection] = useState<InputSelection>(() =>
    initialSelection(workflow?.inputs ?? [], project.assets),
  );
  const [providerId, setProviderId] = useState("");
  const [title, setTitle] = useState("");
  const [priority, setPriority] = useState("0");
  const [problems, setProblems] = useState<string[]>([]);
  const [error, setError] = useState<unknown>(null);
  const [created, setCreated] = useState<JobOut | null>(null);
  const [busy, setBusy] = useState(false);

  if (!workflow) return <Empty>No active workflows. Add one under workflows/ and restart the server.</Empty>;
  const providerById = new Map(providers.map((p) => [p.id, p]));
  const chosenProvider = workflow.providers.includes(providerId) ? providerId : workflow.providers[0] ?? "";

  function chooseWorkflow(id: string) {
    const next = active.find((w) => w.id === id);
    setWorkflowId(id);
    setValues(initialValues(fieldsFromSchema(next?.parameters_schema)));
    setSelection(initialSelection(next?.inputs ?? [], project.assets));
    setProblems([]);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!workflow) return;
    const built = buildParameters(fields, values);
    const chosen = buildInputs(workflow.inputs, selection);
    const found = [...chosen.problems, ...built.problems];
    setProblems(found);
    if (found.length > 0) return;
    setBusy(true);
    setError(null);
    setCreated(null);
    try {
      const job = await api.jobs.create({
        project_id: project.id,
        workflow_id: workflow.id,
        provider_id: chosenProvider || null,
        parameters: built.parameters,
        title: title.trim(),
        priority: Number(priority) || 0,
        inputs: chosen.inputs,
      });
      setCreated(job);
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
          <label htmlFor="job-workflow">Workflow</label>
          <select id="job-workflow" value={workflow.id} onChange={(e) => chooseWorkflow(e.target.value)}>
            {active.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name} (v{w.version})
              </option>
            ))}
          </select>
          {workflow.description ? <small className="hint">{workflow.description}</small> : null}
        </div>
        <div className="field">
          <label htmlFor="job-provider">Provider</label>
          <select id="job-provider" value={chosenProvider} onChange={(e) => setProviderId(e.target.value)}>
            {workflow.providers.map((id) => {
              const provider = providerById.get(id);
              const state = provider ? `${provider.cost_class}${provider.enabled ? "" : ", off"}` : "unknown";
              return (
                <option key={id} value={id}>
                  {provider?.name ?? id} ({state})
                </option>
              );
            })}
          </select>
          <small className="hint">Providers that are off or not free are refused by the spend policy.</small>
        </div>
        <div className="field">
          <label htmlFor="job-title">Job title</label>
          <input id="job-title" maxLength={200} placeholder="(optional)" value={title}
            onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="job-priority">Priority</label>
          <input id="job-priority" type="number" min={-10} max={10} step={1} value={priority}
            onChange={(e) => setPriority(e.target.value)} />
          <small className="hint">Higher runs first (-10 to 10).</small>
        </div>
      </div>
      {workflow.inputs.length > 0 ? (
        <>
          <h3>Input files</h3>
          <InputPicker
            rules={workflow.inputs}
            assets={project.assets}
            selection={selection}
            titles={Object.fromEntries(project.jobs.map((job) => [job.id, job.title]))}
            onChange={(role, ids) => setSelection((previous) => ({ ...previous, [role]: ids }))}
          />
        </>
      ) : null}
      <h3>Parameters</h3>
      <ParameterForm
        fields={fields}
        values={values}
        onChange={(name, value) => setValues((previous) => ({ ...previous, [name]: value }))}
      />
      {problems.length > 0 ? (
        <div className="notice danger" role="alert">
          <ul>
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <Problem error={error} />
      {created ? <JobOutcome job={created} /> : null}
      <div className="actions">
        <button type="submit" className="primary" disabled={busy}>
          Request job
        </button>
      </div>
    </form>
  );
}

export function ProjectDetailPage({ id }: { id: string }) {
  const project = useResource((signal) => api.projects.get(id, { signal }), [id], 5000);
  const workflows = useResource((signal) => api.workflows({ signal }), []);
  const providers = useResource((signal) => api.providers.list({ signal }), []);
  const [actionError, setActionError] = useState<unknown>(null);

  const data = project.data;
  if (!data) {
    return (
      <>
        <PageHeader title="Project" />
        {project.error ? <Problem error={project.error} /> : <Loading />}
      </>
    );
  }

  async function setArchived(archived: boolean) {
    setActionError(null);
    try {
      await api.projects.update(id, { archived });
      project.reload();
    } catch (caught) {
      setActionError(caught);
    }
  }

  const channel = data.channel;
  return (
    <>
      <PageHeader
        title={data.title}
        subtitle={
          <>
            <Badge value={data.status} /> {label(data.format)} for {channel.name}
            {channel.monetised ? " (monetised)" : ""}
            {data.archived_at ? <> <Badge value="archived" /></> : null}
          </>
        }
        actions={
          <button type="button" onClick={() => setArchived(!data.archived_at)}>
            {data.archived_at ? "Restore" : "Archive"}
          </button>
        }
      />
      <Problem error={actionError} />
      <Problem error={project.error} />

      <Section title="Details">
        <KeyValues
          items={[
            ["Brief", data.brief],
            ["Channel", `${channel.name} (${label(channel.kind)}, ${label(channel.audience)})`],
            ["Monetised", channel.monetised ? "Yes: non-commercial model licences are refused" : "No"],
            ["Created by", data.created_by],
            ["Created", formatDateTime(data.created_at)],
            ["Updated", formatDateTime(data.updated_at)],
          ]}
        />
      </Section>

      <PipelineSections project={data} onChanged={project.reload} />
      <UploadsSection project={data} />

      {data.archived_at ? null : (
        <Section title="New job">
          {workflows.data && providers.data ? (
            <NewJobForm
              project={data}
              workflows={workflows.data}
              providers={providers.data}
              onCreated={project.reload}
            />
          ) : (
            <>
              <Problem error={workflows.error ?? providers.error} />
              <Loading />
            </>
          )}
        </Section>
      )}

      <Section title="Jobs">
        <JobTable jobs={data.jobs} empty="No jobs in this project yet." />
      </Section>

      <Section title="Files">
        {data.assets.length === 0 ? (
          <Empty>No files yet. Completed jobs add their results here.</Empty>
        ) : (
          <div className="assets">
            {byJob(data.assets).map((asset) => (
              <AssetPreview key={asset.id} asset={asset} />
            ))}
          </div>
        )}
      </Section>

      <Section title="Approvals">
        {data.approvals.length === 0 ? (
          <Empty>No approvals for this project.</Empty>
        ) : (
          <ul className="plain-list">
            {data.approvals.map((approval) => (
              <li key={approval.id}>
                <Badge value={approval.status} /> {sentence(approval.action)}: {approval.title}{" "}
                <span className="muted">{timeAgo(approval.requested_at)}</span>
                {approval.status === "pending" ? (
                  <>
                    {" "}- <Link to="/approvals">decide</Link>
                  </>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}
